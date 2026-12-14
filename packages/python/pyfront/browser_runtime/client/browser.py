"""Python wrappers for browser Web APIs executed over the internal JS bridge."""

from __future__ import annotations

import inspect
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from .reactive import State, current_scope

if TYPE_CHECKING:
    import asyncio


def _invoke_cb(fn: Callable[..., Any], payload: Any) -> None:
    sig = inspect.signature(fn)
    positional = [
        p
        for p in sig.parameters.values()
        if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD, p.VAR_POSITIONAL)
    ]
    res = fn() if not positional else fn(payload)
    if inspect.isawaitable(res):
        import asyncio

        asyncio.ensure_future(res)


def _matches_accept(name: str, mime_type: str, accept: Sequence[str]) -> bool:
    if not accept:
        return True
    lname = name.lower()
    lmime = (mime_type or "").lower()
    for raw in accept:
        pat = raw.strip().lower()
        if not pat:
            continue
        if pat.startswith(".") and lname.endswith(pat):
            return True
        if pat.endswith("/*") and lmime.startswith(pat[:-1]):
            return True
        if lmime == pat:
            return True
    return False


class _BridgeTransport:
    """Routes browser API calls from Pyodide Worker to the main-thread JS bridge."""

    def __init__(self) -> None:
        self._send_async: Callable[[str, str, str, list[Any]], None] | None = None
        self._send_binary: Callable[[str, str, str, list[Any], bytes], None] | None = None
        self._pending: dict[str, asyncio.Future[Any]] = {}
        self._subscriptions: dict[str, Callable[[Any], Any]] = {}
        self._seq = 0
        self._sub_seq = 0
        self._mem_storage: dict[str, str] = {}
        self._session_storage: dict[str, str] = {}
        self._theme = "light"
        self._title = "PyFront"
        self._path = "/"
        self._path_state: State[str] = State("/", name="browser_location")

    def configure(
        self,
        *,
        send_async: Callable[[str, str, str, list[Any]], None],
        send_binary: Callable[[str, str, str, list[Any], bytes], None] | None = None,
        initial_path: str = "/",
        initial_theme: str = "light",
        initial_storage: dict[str, str] | None = None,
    ) -> None:
        self._send_async = send_async
        self._send_binary = send_binary
        clean_path = initial_path if initial_path.startswith("/") else f"/{initial_path}"
        self._path = clean_path
        self._path_state.set(clean_path)
        self._theme = initial_theme
        if initial_storage is not None:
            self._mem_storage = dict(initial_storage)

    def notify(self, namespace: str, method: str, args: list[Any]) -> None:
        if self._send_async is not None:
            self._send_async("", namespace, method, args)

    def notify_binary(
        self, namespace: str, method: str, args: list[Any], raw: bytes
    ) -> None:
        if self._send_binary is not None:
            self._send_binary("", namespace, method, args, raw)

    def next_sub_id(self, prefix: str = "sub") -> str:
        self._sub_seq += 1
        return f"{prefix}_{self._sub_seq}"

    def subscribe(self, sub_id: str, callback: Callable[[Any], Any]) -> None:
        self._subscriptions[sub_id] = callback

    def unsubscribe(self, sub_id: str) -> None:
        self._subscriptions.pop(sub_id, None)

    def emit_event(self, sub_id: str, data: Any) -> None:
        cb = self._subscriptions.get(sub_id)
        if cb is not None:
            _invoke_cb(cb, data)

    async def call(self, namespace: str, method: str, *args: Any) -> Any:
        if self._send_async is None:
            return None
        import asyncio

        self._seq += 1
        req_id = f"api_{self._seq}"
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[Any] = loop.create_future()
        self._pending[req_id] = fut
        self._send_async(req_id, namespace, method, list(args))
        return await fut

    def resolve(self, req_id: str, value: Any = None, error: str | None = None) -> None:
        fut = self._pending.pop(req_id, None)
        if fut is None or fut.done():
            return
        if error:
            msg = str(error)
            if "Permission" in msg or "NotAllowedError" in msg:
                fut.set_exception(PermissionError(msg))
            else:
                fut.set_exception(RuntimeError(msg))
        else:
            fut.set_result(value)


_TRANSPORT = _BridgeTransport()


class _StorageAPI:
    def __init__(self, namespace: str = "storage") -> None:
        self._namespace = namespace

    def _backing(self) -> dict[str, str]:
        return (
            _TRANSPORT._session_storage
            if self._namespace == "session_storage"
            else _TRANSPORT._mem_storage
        )

    def get(self, key: str, default: str | None = None) -> str | None:
        return self._backing().get(key, default)

    async def get_async(self, key: str, default: str | None = None) -> str | None:
        val = await _TRANSPORT.call(self._namespace, "get", key)
        if val is None:
            return default
        sval = str(val)
        self._backing()[key] = sval
        return sval

    def set(self, key: str, value: str) -> None:
        val = str(value)
        self._backing()[key] = val
        _TRANSPORT.notify(self._namespace, "set", [key, val])

    def remove(self, key: str) -> None:
        self._backing().pop(key, None)
        _TRANSPORT.notify(self._namespace, "remove", [key])

    def clear(self) -> None:
        self._backing().clear()
        _TRANSPORT.notify(self._namespace, "clear", [])


class _DocumentAPI:
    @property
    def theme(self) -> str:
        return _TRANSPORT._theme

    def set_title(self, title: str) -> None:
        _TRANSPORT._title = title
        _TRANSPORT.notify("document", "set_title", [title])

    def set_theme(self, mode: str) -> None:
        clean = "dark" if mode == "dark" else "light"
        _TRANSPORT._theme = clean
        _TRANSPORT.notify("document", "set_theme", [clean])

    def toggle_theme(self) -> str:
        nxt = "dark" if _TRANSPORT._theme == "light" else "light"
        self.set_theme(nxt)
        return nxt


class _LocationAPI:
    @property
    def full_path(self) -> str:
        return _TRANSPORT._path_state.value

    @property
    def path(self) -> str:
        raw = _TRANSPORT._path_state.value
        return raw.split("?", 1)[0] or "/"

    @property
    def search(self) -> str:
        raw = _TRANSPORT._path_state.value
        return raw.split("?", 1)[1] if "?" in raw else ""

    def _normalize(self, target: str) -> str:
        clean = target.strip()
        if not clean:
            return "/"
        return clean if clean.startswith("/") else f"/{clean}"

    def _sync_from_browser(self, full_path: str) -> None:
        clean = self._normalize(full_path)
        _TRANSPORT._path = clean
        _TRANSPORT._path_state.set(clean)

    def navigate(self, path: str) -> None:
        clean = self._normalize(path)
        if clean == _TRANSPORT._path:
            return
        _TRANSPORT._path = clean
        _TRANSPORT._path_state.set(clean)
        _TRANSPORT.notify("location", "navigate", [clean])

    def replace(self, path: str) -> None:
        clean = self._normalize(path)
        _TRANSPORT._path = clean
        _TRANSPORT._path_state.set(clean)
        _TRANSPORT.notify("location", "replace", [clean])

    def back(self) -> None:
        _TRANSPORT.notify("location", "back", [])

    def forward(self) -> None:
        _TRANSPORT.notify("location", "forward", [])


class _ClipboardAPI:
    async def copy_text(self, text: str) -> bool:
        res = await _TRANSPORT.call("clipboard", "copy_text", str(text))
        return bool(res)

    async def read_text(self) -> str:
        res = await _TRANSPORT.call("clipboard", "read_text")
        return "" if res is None else str(res)


@dataclass(frozen=True, slots=True)
class BrowserFile:
    """Metadata and lazy binary/text accessors for a user-selected or dropped file."""

    id: str
    name: str
    size: int
    mime_type: str = "application/octet-stream"
    max_size_bytes: int = 10_485_760

    @classmethod
    def from_dict(
        cls,
        raw: dict[str, Any],
        *,
        max_size_bytes: int = 10_485_760,
    ) -> BrowserFile:
        return cls(
            id=str(raw["id"]),
            name=str(raw.get("name", "file")),
            size=int(raw.get("size", 0)),
            mime_type=str(raw.get("mime_type") or "application/octet-stream"),
            max_size_bytes=max_size_bytes,
        )

    async def read_bytes(self) -> bytes:
        if self.size > self.max_size_bytes:
            raise ValueError(
                f"File {self.name!r} ({self.size} bytes) exceeds max limit ({self.max_size_bytes})."
            )
        res = await _TRANSPORT.call("files", "read_bytes", self.id, self.max_size_bytes)
        if not isinstance(res, (bytes, bytearray, memoryview)):
            raise RuntimeError(f"Expected binary response reading {self.name!r}.")
        return bytes(res)

    async def read_text(self, encoding: str = "utf-8") -> str:
        raw = await self.read_bytes()
        return raw.decode(encoding)

    async def preview_url(self) -> str:
        url = await _TRANSPORT.call("files", "preview_url", self.id)
        if not url:
            raise RuntimeError(f"Unable to create preview object URL for {self.name!r}.")
        return str(url)

    def revoke_preview(self, url: str) -> None:
        if url:
            _TRANSPORT.notify("files", "revoke_preview", [url])

    async def upload(
        self,
        url: str = "/_pyfront/upload",
        *,
        handler: str = "default",
        on_progress: Callable[[int, int, float], Any] | None = None,
    ) -> dict[str, Any]:
        if self.size > self.max_size_bytes:
            raise ValueError(
                f"File {self.name!r} ({self.size} B) exceeds max upload ({self.max_size_bytes} B)."
            )
        sub_id = _TRANSPORT.next_sub_id("up")
        if on_progress is not None:

            def _on_prog(ev: Any) -> None:
                if isinstance(ev, dict):
                    loaded = int(ev.get("loaded", 0))
                    total = int(ev.get("total", self.size or 1))
                    pct = float(ev.get("percent", 0.0))
                    on_progress(loaded, total, pct)

            _TRANSPORT.subscribe(sub_id, _on_prog)
        try:
            target_url = f"{url}?handler={handler}" if handler != "default" else url
            res = await _TRANSPORT.call(
                "files",
                "upload",
                self.id,
                target_url,
                self.name,
                self.mime_type,
                sub_id,
                self.max_size_bytes,
            )
            return dict(res or {})
        finally:
            _TRANSPORT.unsubscribe(sub_id)


class _FileAPI:
    """Python-first browser File selection, validation, binary read, download, and upload API."""

    async def pick(
        self,
        *,
        multiple: bool = False,
        accept: Sequence[str] | str = (),
        max_size_bytes: int = 10_485_760,
    ) -> list[BrowserFile]:
        patterns = [accept] if isinstance(accept, str) else list(accept)
        raw_list = await _TRANSPORT.call(
            "files",
            "pick",
            bool(multiple),
            ",".join(patterns),
            int(max_size_bytes),
        )
        if not raw_list:
            return []
        files = [BrowserFile.from_dict(item, max_size_bytes=max_size_bytes) for item in raw_list]
        return self.validate(files, accept=patterns, max_size_bytes=max_size_bytes)

    def validate(
        self,
        files: Sequence[BrowserFile | dict[str, Any]],
        *,
        accept: Sequence[str] = (),
        max_size_bytes: int = 10_485_760,
    ) -> list[BrowserFile]:
        out: list[BrowserFile] = []
        for item in files:
            bf = (
                item
                if isinstance(item, BrowserFile)
                else BrowserFile.from_dict(item, max_size_bytes=max_size_bytes)
            )
            if bf.size > max_size_bytes:
                raise ValueError(
                    f"File {bf.name!r} ({bf.size} bytes) exceeds limit of {max_size_bytes} bytes."
                )
            if accept and not _matches_accept(bf.name, bf.mime_type, accept):
                raise ValueError(
                    f"File {bf.name!r} ({bf.mime_type!r}) does not match "
                    f"accepted types {list(accept)!r}."
                )
            out.append(bf)
        return out

    def download_bytes(
        self,
        filename: str,
        data: bytes | bytearray | memoryview,
        *,
        mime_type: str = "application/octet-stream",
    ) -> None:
        _TRANSPORT.notify_binary("files", "download_bytes", [filename, mime_type], bytes(data))

    def download_text(
        self,
        filename: str,
        text: str,
        *,
        mime_type: str = "text/plain;charset=utf-8",
    ) -> None:
        self.download_bytes(filename, text.encode("utf-8"), mime_type=mime_type)


def _resolve_target(target: str | Any) -> str:
    if isinstance(target, str):
        return target
    from .vdom import get_mounted_node_id

    mounted = get_mounted_node_id(target)
    if mounted:
        return mounted
    props = getattr(target, "props", None)
    if isinstance(props, dict) and props.get("test_id"):
        return str(props["test_id"])
    raise ValueError("Target must be a node ID, test_id, or mounted VNode.")


class BrowserAPI:
    """Developer-facing Python API for browser facilities (no raw JS required)."""

    storage = _StorageAPI("storage")
    session_storage = _StorageAPI("session_storage")
    document = _DocumentAPI()
    location = _LocationAPI()
    clipboard = _ClipboardAPI()
    files = _FileAPI()

    def focus(self, target: str | Any) -> None:
        _TRANSPORT.notify("dom", "focus", [_resolve_target(target)])

    async def sleep(self, seconds: float) -> None:
        import asyncio

        await asyncio.sleep(seconds)

    async def window_size(self) -> dict[str, int]:
        res = await _TRANSPORT.call("window", "size")
        if isinstance(res, dict):
            return {"width": int(res.get("width", 0)), "height": int(res.get("height", 0))}
        return {"width": 0, "height": 0}

    def scroll_to(
        self, x: int | float = 0, y: int | float = 0, *, behavior: str = "auto"
    ) -> None:
        _TRANSPORT.notify("window", "scroll_to", [float(x), float(y), behavior])

    def _register_observer(
        self,
        method: str,
        callback: Callable[[Any], Any],
        args_factory: Callable[[], list[Any]],
        *,
        prefix: str = "obs",
    ) -> Callable[[], None]:
        sub_id = _TRANSPORT.next_sub_id(prefix)
        stopped = False
        started = False

        def _start() -> None:
            nonlocal started
            if stopped or started:
                return
            started = True
            _TRANSPORT.subscribe(sub_id, callback)
            _TRANSPORT.notify("observer", method, [sub_id, *args_factory()])

        def _stop() -> None:
            nonlocal stopped
            if stopped:
                return
            stopped = True
            _TRANSPORT.unsubscribe(sub_id)
            if started:
                _TRANSPORT.notify("observer", "unobserve", [sub_id])

        scope = current_scope()
        if scope is not None:
            from .reactive import on_mount

            on_mount(_start)
            scope.on_cleanup(_stop)
        else:
            _start()
        return _stop

    def observe_resize(
        self, target: str | Any, callback: Callable[[dict[str, float]], Any]
    ) -> Callable[[], None]:
        """Observe size changes (`{width, height}`) on a mounted element or `test_id`."""
        return self._register_observer(
            "observe_resize", callback, lambda: [_resolve_target(target)], prefix="resize"
        )

    def observe_intersection(
        self,
        target: str | Any,
        callback: Callable[[dict[str, Any]], Any],
        *,
        threshold: float = 0.0,
    ) -> Callable[[], None]:
        """Observe viewport intersection (`{is_intersecting, intersection_ratio}`)."""
        return self._register_observer(
            "observe_intersection",
            callback,
            lambda: [_resolve_target(target), float(threshold)],
            prefix="inter",
        )

    def observe_window_resize(
        self, callback: Callable[[dict[str, int]], Any]
    ) -> Callable[[], None]:
        return self._register_observer("observe_window_resize", callback, list, prefix="winr")

    def observe_scroll(
        self, callback: Callable[[dict[str, float]], Any]
    ) -> Callable[[], None]:
        return self._register_observer("observe_scroll", callback, list, prefix="scroll")

    def on_visibility_change(
        self, callback: Callable[[dict[str, Any]], Any]
    ) -> Callable[[], None]:
        return self._register_observer("on_visibility_change", callback, list, prefix="vis")

    def set_timeout(self, delay_ms: int | float, callback: Callable[[], Any]) -> Callable[[], None]:
        import asyncio

        cancelled = False

        async def _runner() -> None:
            await asyncio.sleep(max(0.0, float(delay_ms) / 1000.0))
            if not cancelled:
                res = callback()
                if inspect.isawaitable(res):
                    await res

        task = asyncio.ensure_future(_runner())

        def _cancel() -> None:
            nonlocal cancelled
            cancelled = True
            if not task.done():
                task.cancel()

        scope = current_scope()
        if scope is not None:
            scope.on_cleanup(_cancel)
        return _cancel

    def set_interval(
        self, interval_ms: int | float, callback: Callable[[], Any]
    ) -> Callable[[], None]:
        import asyncio

        cancelled = False

        async def _runner() -> None:
            delay_s = max(0.01, float(interval_ms) / 1000.0)
            while not cancelled:
                await asyncio.sleep(delay_s)
                if cancelled:
                    break
                res = callback()
                if inspect.isawaitable(res):
                    await res

        task = asyncio.ensure_future(_runner())

        def _cancel() -> None:
            nonlocal cancelled
            cancelled = True
            if not task.done():
                task.cancel()

        scope = current_scope()
        if scope is not None:
            scope.on_cleanup(_cancel)
        return _cancel


browser = BrowserAPI()
