"""Authenticated WebSocket RPC client running inside Pyodide Web Worker."""

from __future__ import annotations

import inspect
import json
from collections.abc import AsyncIterator, Callable
from typing import TYPE_CHECKING, Any

from .reactive import current_scope

if TYPE_CHECKING:
    import asyncio


class PyFrontRPCError(RuntimeError):
    """Raised when the WebSocket RPC transport fails or disconnects."""


class PyFrontServerError(RuntimeError):
    """Raised in browser Python when an explicit @app.server function fails."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"[{code}] {message}")
        self.code = code
        self.message = message


class RPCClient:
    """Correlates async Python RPC calls over WS /_pyfront/rpc with reconnect support."""

    def __init__(self) -> None:
        self._ws_url: str = ""
        self._ws: Any = None
        self._connected = False
        self._connect_waiters: list[asyncio.Future[None]] = []
        self._pending: dict[str, asyncio.Future[Any]] = {}
        self._streams: dict[str, asyncio.Queue[tuple[str, Any]]] = {}
        self._event_listeners: dict[str, list[Callable[[Any], Any]]] = {}
        self._seq = 0
        self._reconnect_attempt = 0
        self._disposed = False
        self._ws_proxies: list[Any] = []
        self.ws_sent_count = 0
        self.ws_recv_count = 0

    def configure(self, ws_url: str) -> None:
        self._ws_url = ws_url
        if ws_url and self._event_listeners and self._ws is None:
            self._open_socket()

    def _open_socket(self) -> None:
        if self._disposed or not self._ws_url or self._ws is not None:
            return
        import asyncio

        try:
            from js import WebSocket  # type: ignore[import-not-found]
            from pyodide.ffi import create_proxy  # type: ignore[import-not-found]
        except ImportError:
            return

        for p in self._ws_proxies:
            p.destroy()
        self._ws_proxies.clear()

        ws = WebSocket.new(self._ws_url)
        self._ws = ws

        def _on_open(_ev: Any) -> None:
            self._connected = True
            self._reconnect_attempt = 0
            for fut in list(self._connect_waiters):
                if not fut.done():
                    fut.set_result(None)
            self._connect_waiters.clear()

        def _on_message(ev: Any) -> None:
            self.ws_recv_count += 1
            try:
                msg = json.loads(str(ev.data))
            except Exception:
                return
            self.handle_message(msg)

        def _on_close(ev: Any) -> None:
            self._connected = False
            self._ws = None
            self._reject_all("WebSocket RPC connection closed.")
            code = getattr(ev, "code", 1000)
            if not self._disposed and code != 1008:
                asyncio.ensure_future(self._schedule_reconnect())

        for ev_name, fn in (("open", _on_open), ("message", _on_message), ("close", _on_close)):
            proxy = create_proxy(fn)
            self._ws_proxies.append(proxy)
            ws.addEventListener(ev_name, proxy)

    async def _schedule_reconnect(self) -> None:
        import asyncio

        delay = min(5.0, 0.25 * (2**self._reconnect_attempt))
        self._reconnect_attempt += 1
        await asyncio.sleep(delay)
        if not self._disposed:
            self._open_socket()

    def _reject_all(self, reason: str) -> None:
        for fut in list(self._pending.values()):
            if not fut.done():
                fut.set_exception(PyFrontRPCError(reason))
        self._pending.clear()
        for q in list(self._streams.values()):
            q.put_nowait(("error", PyFrontRPCError(reason)))
        self._streams.clear()
        for fut in list(self._connect_waiters):
            if not fut.done():
                fut.set_exception(PyFrontRPCError(reason))
        self._connect_waiters.clear()

    def handle_message(self, msg: dict[str, Any]) -> None:
        if msg.get("v") != 2:
            return
        mtype = msg.get("type")
        if mtype == "server_event":
            ev_name = str(msg.get("event", ""))
            payload = msg.get("payload")
            for cb in list(self._event_listeners.get(ev_name, [])):
                res = cb(payload)
                if inspect.isawaitable(res):
                    import asyncio

                    asyncio.ensure_future(res)
            return

        call_id = msg.get("call_id")
        if not call_id:
            return
        cid = str(call_id)
        if mtype == "rpc_stream":
            q = self._streams.get(cid)
            if q is not None:
                q.put_nowait(("chunk", msg.get("chunk")))
            return
        if mtype == "rpc_stream_end":
            q = self._streams.pop(cid, None)
            if q is not None:
                q.put_nowait(("end", bool(msg.get("cancelled", False))))
            return

        fut = self._pending.pop(cid, None)
        if mtype == "rpc_result":
            if fut is not None and not fut.done():
                fut.set_result(msg.get("value"))
            return
        if mtype == "rpc_error":
            err = PyFrontServerError(
                str(msg.get("code", "HANDLER_ERROR")),
                str(msg.get("message", "Server error")),
            )
            if fut is not None and not fut.done():
                fut.set_exception(err)
            q = self._streams.pop(cid, None)
            if q is not None:
                q.put_nowait(("error", err))

    async def _ensure_connected(self, timeout: float = 10.0) -> None:
        if self._connected:
            return
        if not self._ws_url:
            raise PyFrontRPCError("RPC server URL is not configured.")
        import asyncio

        if self._ws is None:
            self._open_socket()
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[None] = loop.create_future()
        self._connect_waiters.append(fut)
        await asyncio.wait_for(fut, timeout=timeout)

    async def call(self, fn_name: str, *args: Any, **kwargs: Any) -> Any:
        import asyncio

        await self._ensure_connected()
        self._seq += 1
        call_id = f"rpc_{self._seq}"
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[Any] = loop.create_future()
        self._pending[call_id] = fut
        envelope = json.dumps(
            {
                "v": 2,
                "type": "rpc",
                "call_id": call_id,
                "fn": fn_name,
                "args": list(args),
                "kwargs": kwargs,
            }
        )
        self._ws.send(envelope)
        self.ws_sent_count += 1
        return await fut

    def stream(self, fn_name: str, *args: Any, **kwargs: Any) -> RPCStream:
        """Invoke a streaming `@app.server` async generator returning an async stream."""
        self._seq += 1
        call_id = f"rpc_{self._seq}"
        return RPCStream(self, call_id=call_id, fn_name=fn_name, args=args, kwargs=kwargs)

    async def cancel(self, call_id: str) -> None:
        self._streams.pop(call_id, None)
        if self._connected and self._ws is not None:
            self._ws.send(json.dumps({"v": 2, "type": "rpc_cancel", "call_id": call_id}))
            self.ws_sent_count += 1

    def on_event(self, event_name: str, callback: Callable[[Any], Any]) -> Callable[[], None]:
        listeners = self._event_listeners.setdefault(event_name, [])
        listeners.append(callback)
        if self._ws_url and self._ws is None:
            self._open_socket()

        def _unsubscribe() -> None:
            lst = self._event_listeners.get(event_name)
            if lst and callback in lst:
                lst.remove(callback)

        scope = current_scope()
        if scope is not None:
            scope.on_cleanup(_unsubscribe)
        return _unsubscribe


class RPCStream(AsyncIterator[Any]):
    """Async iterator for streaming chunks from `@app.server` async generators."""

    def __init__(
        self,
        client: RPCClient,
        *,
        call_id: str,
        fn_name: str,
        args: tuple[Any, ...],
        kwargs: dict[str, Any],
    ) -> None:
        self._client = client
        self.call_id = call_id
        self._fn_name = fn_name
        self._args = list(args)
        self._kwargs = dict(kwargs)
        self._started = False
        self._done = False
        self.cancelled = False
        self._queue: asyncio.Queue[tuple[str, Any]] | None = None

    def __aiter__(self) -> RPCStream:
        return self

    async def _start(self) -> None:
        import asyncio

        self._started = True
        self._queue = asyncio.Queue()
        self._client._streams[self.call_id] = self._queue
        await self._client._ensure_connected()
        envelope = json.dumps(
            {
                "v": 2,
                "type": "rpc",
                "call_id": self.call_id,
                "fn": self._fn_name,
                "args": self._args,
                "kwargs": self._kwargs,
            }
        )
        self._client._ws.send(envelope)
        self._client.ws_sent_count += 1

    async def cancel(self) -> None:
        self.cancelled = True
        self._done = True
        await self._client.cancel(self.call_id)
        if self._queue is not None:
            self._queue.put_nowait(("end", True))

    async def __anext__(self) -> Any:
        if self._done:
            raise StopAsyncIteration
        if not self._started:
            await self._start()
        assert self._queue is not None
        kind, val = await self._queue.get()
        if kind == "chunk":
            return val
        self._done = True
        if kind == "error":
            raise val
        self.cancelled = bool(val)
        raise StopAsyncIteration


_DEFAULT_RPC = RPCClient()


async def rpc(fn_name: str, *args: Any, **kwargs: Any) -> Any:
    """Explicitly invoke a @app.server Python function on the backend."""
    return await _DEFAULT_RPC.call(fn_name, *args, **kwargs)


def rpc_stream(fn_name: str, *args: Any, **kwargs: Any) -> RPCStream:
    """Stream yielded items from an async-generator `@app.server` handler."""
    return _DEFAULT_RPC.stream(fn_name, *args, **kwargs)


def on_server_event(event_name: str, callback: Callable[[Any], Any]) -> Callable[[], None]:
    """Subscribe to server-pushed events sent via `await session.emit(event, payload)`."""
    return _DEFAULT_RPC.on_event(event_name, callback)
