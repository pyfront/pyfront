"""Starlette ASGI application serving self-hosted Pyodide runtime and RPC backend."""

from __future__ import annotations

import asyncio
import functools
import hashlib
import html
import inspect
import json
import logging
import mimetypes
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import unquote, urlparse

import anyio
from starlette.applications import Starlette
from starlette.middleware.gzip import GZipMiddleware
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response
from starlette.routing import Route, WebSocketRoute
from starlette.websockets import WebSocket, WebSocketDisconnect

from pyfront.browser_runtime.assets import (
    PYODIDE_VERSION,
    THREE_VERSION,
    collect_runtime_client_package,
    get_bridge_asset,
    resolve_pyodide_dir,
    resolve_three_dir,
    runtime_bundle_hash,
)
from pyfront.browser_runtime.boundary import collect_client_bundle
from pyfront.browser_runtime.protocol import (
    RPC_PROTOCOL_VERSION,
    rpc_error_envelope,
    rpc_pong_envelope,
    rpc_result_envelope,
    rpc_stream_chunk_envelope,
    rpc_stream_end_envelope,
    server_event_envelope,
    validate_rpc_client_envelope,
)
from pyfront.browser_runtime.single_file import extract_single_file_client_bundle
from pyfront.deps.cache import resolve_package_cache_dir, verify_client_packages
from pyfront.deps.config import PyFrontConfig, find_pyfront_toml, load_pyfront_toml
from pyfront.deps.resolver import (
    PyFrontLock,
    build_pyodide_lock_payload,
    load_lockfile,
    locked_import_names,
    resolve_client_dependencies,
)
from pyfront.protocol.messages import ErrorCode, ProtocolValidationError
from pyfront.server.session import InMemorySessionStore, SessionStore

if TYPE_CHECKING:
    from pyfront.core.app import App

logger = logging.getLogger("pyfront.browser_runtime.server")

mimetypes.add_type("application/javascript", ".mjs")
mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("application/wasm", ".wasm")
mimetypes.add_type("model/gltf-binary", ".glb")
mimetypes.add_type("model/gltf+json", ".gltf")

_ALLOWED_PROJECT_ASSET_EXTS = frozenset(
    {
        ".png",
        ".jpg",
        ".jpeg",
        ".webp",
        ".gif",
        ".bmp",
        ".svg",
        ".glb",
        ".gltf",
        ".bin",
        ".hdr",
        ".exr",
        ".json",
    }
)

_PYODIDE_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Content-Security-Policy": (
        "default-src 'self'; "
        "script-src 'self' 'wasm-unsafe-eval'; "
        "worker-src 'self'; "
        "style-src 'self' 'unsafe-inline'; "
        "connect-src 'self' ws: wss:; "
        "img-src 'self' data: blob:; "
        "object-src 'none'; "
        "base-uri 'self';"
    ),
}


def _is_origin_allowed(
    origin: str | None, host_header: str | None, allowed: list[str] | None
) -> bool:
    if allowed is not None:
        return origin in allowed
    if not origin:
        return True
    parsed = urlparse(origin)
    if not parsed.netloc:
        return False
    if host_header is None:
        return parsed.hostname in ("localhost", "127.0.0.1", "::1")
    return parsed.netloc.lower() == host_header.lower()


def _render_pyodide_shell(
    *,
    title: str,
    theme: str,
    loading_title: str,
    loading_message: str,
    background_start: bool = True,
    service_worker: bool = True,
) -> str:
    safe_title = html.escape(title, quote=True)
    safe_theme = "dark" if theme == "dark" else "light"
    safe_ltitle = html.escape(loading_title, quote=True)
    safe_lmsg = html.escape(loading_message, quote=True)
    return f"""<!doctype html>
<html lang="en" data-pf-theme="{safe_theme}">
  <head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <meta name="pf-bootstrap" content="/_pyfront/bootstrap">
    <meta name="pf-pyodide-url" content="/_pyfront/pyodide/{PYODIDE_VERSION}">
    <meta name="pf-pyodide-version" content="{PYODIDE_VERSION}">
    <meta name="pf-three-url" content="/_pyfront/three/{THREE_VERSION}">
    <meta name="pf-three-version" content="{THREE_VERSION}">
    <meta name="pf-client-bundle" content="/_pyfront/client/bundle.json">
    <meta name="pf-loading-title" content="{safe_ltitle}">
    <meta name="pf-loading-message" content="{safe_lmsg}">
    <meta name="pf-background-start" content="{"true" if background_start else "false"}">
    <meta name="pf-service-worker" content="{"true" if service_worker else "false"}">
    <title>{safe_title}</title>
    <link rel="modulepreload" href="/_pyfront/pyodide/{PYODIDE_VERSION}/pyodide.mjs">
    <link rel="stylesheet" href="/_pyfront/bridge/styles.css">
  </head>
  <body>
    <div id="pf-root">
      <div id="pf-shell-loader" class="pf-shell-card pf-col pf-gap-md">
        <div class="pf-row pf-gap-md pf-align-center">
          <div class="pf-spinner" aria-hidden="true"></div>
          <h1 class="pf-heading pf-h3">{safe_ltitle}</h1>
        </div>
        <p class="pf-text pf-text-muted">{safe_lmsg}</p>
        <p id="pf-lifecycle-status" class="pf-text pf-text-sm pf-text-muted">not_initialized</p>
      </div>
    </div>
    <script type="module" src="/_pyfront/bridge/main.js"></script>
  </body>
</html>
"""


def build_pyodide_asgi_app(
    app_config: App,
    *,
    session_store: SessionStore | None = None,
) -> Starlette:
    """Create ASGI app serving Pyodide runtime assets, validated client code, and RPC."""
    if app_config.client_file is None and not app_config.pages:
        raise ValueError(
            "App(..., runtime='pyodide') requires either client_file=... or @app.page(...) routes."
        )

    extra_forbidden = list(app_config.server_only_modules)
    client_entry: Path | None = Path(app_config.client_file) if app_config.client_file else None
    client_extras = [Path(p) for p in app_config.client_files]

    if client_entry is not None:
        search_root = client_entry.parent
    else:
        first_page = next(iter(app_config.pages.values()))
        sf = inspect.getsourcefile(first_page)
        search_root = Path(sf).resolve().parent if sf else Path.cwd()

    raw_toml = getattr(app_config, "pyfront_toml", None)
    toml_path = (
        Path(raw_toml).resolve()
        if raw_toml is not None
        else find_pyfront_toml(search_root)
    )
    pf_config: PyFrontConfig | None = load_pyfront_toml(toml_path) if toml_path else None
    lock: PyFrontLock | None = None
    allowed_imports: tuple[str, ...] | None = None
    if pf_config is not None:
        lock_file = pf_config.project_dir / "pyfront.lock.json"
        if lock_file.is_file():
            lock = load_lockfile(lock_file)
        elif pf_config.client.dependencies:
            pdir = Path(app_config.pyodide_dir) if app_config.pyodide_dir else None
            lock = resolve_client_dependencies(pf_config, pyodide_dir=pdir)
        if lock is not None:
            allowed_imports = locked_import_names(lock)

    # Validate execution boundaries eagerly at startup so misconfigured imports fail fast.
    if client_entry is not None:
        entry_module, validated_user_files = collect_client_bundle(
            client_entry,
            extra_files=client_extras,
            extra_forbidden=extra_forbidden,
            allowed_packages=allowed_imports,
        )
        effective_entry_fn = app_config.client_entry_fn
    else:
        entry_module, validated_user_files, effective_entry_fn = extract_single_file_client_bundle(
            app_config,
            extra_forbidden=extra_forbidden,
            allowed_packages=allowed_imports,
        )
    runtime_client_files = collect_runtime_client_package()
    rt_hash = runtime_bundle_hash(runtime_client_files)
    lock_digest = lock.digest() if lock is not None else "none"
    lock_payload = build_pyodide_lock_payload(lock)
    preload_packages = list(lock.preload) if lock is not None else []
    snapshot_enabled = (
        pf_config.runtime.snapshot_cache
        if pf_config is not None
        else bool(getattr(app_config, "snapshot_cache", True))
    )

    store: SessionStore = session_store or InMemorySessionStore(
        ttl_seconds=app_config.session_ttl_seconds
    )

    async def health(_request: Request) -> JSONResponse:
        pyodide_dir = resolve_pyodide_dir(app_config.pyodide_dir)
        pkg_info: dict[str, object] = {"locked": len(lock.packages) if lock else 0}
        if lock is not None and lock.packages:
            cdir = resolve_package_cache_dir(
                pf_config.project_dir if pf_config else search_root,
                pyodide_version=PYODIDE_VERSION,
            )
            if cdir is not None:
                diag = verify_client_packages(lock, cdir)
                pkg_info["ready"] = diag.ready
                pkg_info["cached_ok"] = diag.cached_ok
                pkg_info["missing"] = list(diag.missing)
            else:
                pkg_info["ready"] = False
        return JSONResponse(
            {
                "status": "ok",
                "runtime": "pyodide",
                "pyodide_version": PYODIDE_VERSION,
                "pyodide_available": pyodide_dir is not None,
                "protocol_version": RPC_PROTOCOL_VERSION,
                "dependencies": pkg_info,
            }
        )

    async def serve_bridge(request: Request) -> Response:
        name = str(request.path_params.get("name", ""))
        asset = get_bridge_asset(name)
        if asset is None:
            return Response("Not Found", status_code=404)
        data, content_type = asset
        return Response(
            content=data,
            media_type=content_type,
            headers={"Cache-Control": "no-cache"},
        )

    async def serve_service_worker(_request: Request) -> Response:
        asset = get_bridge_asset("sw.js")
        if asset is None:
            return Response("Not Found", status_code=404)
        data, content_type = asset
        worker_source = data.decode("utf-8").replace(
            "__PYODIDE_VERSION__", PYODIDE_VERSION
        ).replace("__THREE_VERSION__", THREE_VERSION)
        return Response(
            content=worker_source.encode("utf-8"),
            media_type=content_type,
            headers={
                "Cache-Control": "no-cache",
                "Service-Worker-Allowed": "/",
            },
        )

    async def serve_pyodide(request: Request) -> Response:
        pyodide_dir = resolve_pyodide_dir(app_config.pyodide_dir)
        if pyodide_dir is None:
            return JSONResponse(
                {
                    "error": f"Self-hosted Pyodide {PYODIDE_VERSION} assets not found.",
                    "hint": (
                        "Provide pyodide_dir=... or place assets under "
                        ".pyfront/runtime/pyodide/314.0.8."
                    ),
                },
                status_code=503,
            )

        rel_path = str(request.path_params.get("path", "")).strip("/")
        if not rel_path or ".." in Path(rel_path).parts or "\\" in rel_path:
            return Response("Not Found", status_code=404)

        target = (pyodide_dir / rel_path).resolve()
        if not target.is_relative_to(pyodide_dir) or not target.is_file():
            return Response("Not Found", status_code=404)

        data = target.read_bytes()
        if rel_path.endswith(".mjs") or rel_path.endswith(".js"):
            content_type = "application/javascript; charset=utf-8"
        elif rel_path.endswith(".wasm"):
            content_type = "application/wasm"
        elif rel_path.endswith(".json"):
            content_type = "application/json; charset=utf-8"
        elif rel_path.endswith(".zip"):
            content_type = "application/zip"
        else:
            mime, _ = mimetypes.guess_type(rel_path)
            content_type = mime or "application/octet-stream"

        return Response(
            content=data,
            media_type=content_type,
            headers={"Cache-Control": "public, max-age=31536000, immutable"},
        )

    _three_bare_import_re = re.compile(
        r"""(\}\s*from\s+|import\s+[\w*{}\s,]+\s+from\s+)(['"])three\2"""
    )

    async def serve_three(request: Request) -> Response:
        three_dir = resolve_three_dir(getattr(app_config, "three_dir", None))
        if three_dir is None:
            return JSONResponse(
                {
                    "error": f"Self-hosted Three.js {THREE_VERSION} assets not found.",
                    "hint": (
                        "Run `pyfront runtime fetch --three` to cache verified Three.js assets."
                    ),
                },
                status_code=503,
            )

        rel_path = str(request.path_params.get("path", "")).strip("/")
        if not rel_path or ".." in Path(rel_path).parts or "\\" in rel_path:
            return Response("Not Found", status_code=404)

        target = (three_dir / rel_path).resolve()
        if not target.is_relative_to(three_dir.resolve()) or not target.is_file():
            return Response("Not Found", status_code=404)

        data = target.read_bytes()
        if rel_path.endswith((".js", ".mjs")):
            # Resolve bare `'three'` imports inside jsm addons at serve time so files stay
            # byte-identical on disk for SHA-256 checks while keeping strict CSP intact.
            if rel_path.startswith("examples/jsm/"):
                text = data.decode("utf-8")
                text = _three_bare_import_re.sub(
                    rf"\1'/_pyfront/three/{THREE_VERSION}/build/three.module.js'",
                    text,
                )
                data = text.encode("utf-8")
            content_type = "application/javascript; charset=utf-8"
        elif rel_path.endswith(".json"):
            content_type = "application/json; charset=utf-8"
        else:
            mime, _ = mimetypes.guess_type(rel_path)
            content_type = mime or "application/octet-stream"

        return Response(
            content=data,
            media_type=content_type,
            headers={"Cache-Control": "public, max-age=31536000, immutable"},
        )

    async def serve_package(request: Request) -> Response:
        req_ver = str(request.path_params.get("version", ""))
        rel_name = str(request.path_params.get("file_name", "")).strip("/")
        if (
            req_ver != PYODIDE_VERSION
            or not rel_name
            or "/" in rel_name
            or "\\" in rel_name
            or ".." in rel_name
        ):
            return Response("Not Found", status_code=404)

        project_base = pf_config.project_dir if pf_config else search_root
        cdir = resolve_package_cache_dir(project_base, pyodide_version=req_ver)
        target: Path | None = None
        if cdir is not None:
            cand = (cdir / rel_name).resolve()
            if cand.is_relative_to(cdir) and cand.is_file():
                target = cand
        if target is None and pf_config and pf_config.client.wheelhouse:
            wh_dir = (pf_config.project_dir / pf_config.client.wheelhouse).resolve()
            cand = (wh_dir / rel_name).resolve()
            if cand.is_relative_to(wh_dir) and cand.is_file():
                target = cand

        if target is None:
            return JSONResponse(
                {
                    "error": f"Client package file {rel_name!r} not found in local cache.",
                    "hint": "Run `pyfront deps fetch` to cache locked browser wheels.",
                },
                status_code=503,
            )

        data = target.read_bytes()
        ctype = (
            "application/zip"
            if rel_name.endswith((".whl", ".zip"))
            else "application/octet-stream"
        )
        return Response(
            content=data,
            media_type=ctype,
            headers={"Cache-Control": "public, max-age=31536000, immutable"},
        )

    async def client_bundle(request: Request) -> JSONResponse:
        # Re-validate on request if debug=True so live edits still enforce boundaries.
        payload_entry_fn = effective_entry_fn
        if app_config.debug and client_entry is not None:
            mod_name, user_files = collect_client_bundle(
                client_entry,
                extra_files=client_extras,
                extra_forbidden=extra_forbidden,
                allowed_packages=allowed_imports,
            )
        elif app_config.debug:
            mod_name, user_files, payload_entry_fn = extract_single_file_client_bundle(
                app_config,
                extra_forbidden=extra_forbidden,
                allowed_packages=allowed_imports,
            )
        else:
            mod_name, user_files = entry_module, validated_user_files
        payload: dict[str, object] = {
            "v": RPC_PROTOCOL_VERSION,
            "entry_module": mod_name,
            "entry_fn": payload_entry_fn,
            "runtime_hash": rt_hash,
            "lock_digest": lock_digest,
            "lock_contents": lock_payload,
            "preload_packages": preload_packages,
            "package_base_url": f"/_pyfront/packages/{PYODIDE_VERSION}/",
            "snapshot_cache": snapshot_enabled,
            "runtime_files": runtime_client_files,
            "user_files": user_files,
        }
        if request.query_params.get("split") != "1":
            payload["files"] = {**runtime_client_files, **user_files}
        return JSONResponse(payload, headers={"Cache-Control": "no-store"})

    async def bootstrap(request: Request) -> JSONResponse:
        path = request.query_params.get("path", "/") or "/"
        session = store.create(path=path, handlers={}, signals={})
        return JSONResponse(
            {
                "v": RPC_PROTOCOL_VERSION,
                "session_id": session.session_id,
                "session_token": session.session_token,
                "path": path,
                "title": app_config.title,
                "theme": app_config.theme.mode,
                "theme_tokens": app_config.theme.validated_tokens(),
                "pyodide_version": PYODIDE_VERSION,
                "pyodide_url": f"/_pyfront/pyodide/{PYODIDE_VERSION}",
                "three_version": THREE_VERSION,
                "three_url": f"/_pyfront/three/{THREE_VERSION}",
                "client_bundle_url": "/_pyfront/client/bundle.json",
                "rpc_url": "/_pyfront/rpc",
                "debug": bool(app_config.debug),
            },
            headers={"Cache-Control": "no-store"},
        )

    async def rpc_ws(websocket: WebSocket) -> None:
        origin = websocket.headers.get("origin")
        host = websocket.headers.get("host")
        if not _is_origin_allowed(origin, host, app_config.allowed_origins):
            await websocket.close(code=1008, reason="Origin not allowed")
            return

        session_id = websocket.query_params.get("session_id", "")
        token = websocket.query_params.get("token", "")
        session = store.get(session_id)
        if session is None or not session.verify_token(token):
            await websocket.accept()
            await websocket.send_json(
                rpc_error_envelope(
                    code=ErrorCode.SESSION_EXPIRED if session is None else ErrorCode.UNAUTHORIZED,
                    message="Session invalid or expired.",
                    recoverable=True,
                )
            )
            await websocket.close(code=1008, reason="Unauthorized session")
            return

        await websocket.accept()
        store.touch(session.session_id)
        ws_send_lock = asyncio.Lock()
        ws_closed = False
        active_tasks: dict[str, asyncio.Task[None]] = {}
        event_seq = 0

        async def _safe_send(data: dict[str, Any]) -> bool:
            if ws_closed:
                return False
            async with ws_send_lock:
                if ws_closed:
                    return False
                try:
                    await websocket.send_json(data)
                    return True
                except Exception:  # noqa: BLE001
                    return False

        async def _emit_server_event(event_name: str, payload: Any = None) -> bool:
            nonlocal event_seq
            event_seq += 1
            return await _safe_send(
                server_event_envelope(event=event_name, seq=event_seq, payload=payload)
            )

        session._emit_fn = _emit_server_event

        async def _run_rpc_task(
            call_id: str,
            fn_name: str,
            handler: Any,
            args: list[Any],
            kwargs: dict[str, Any],
        ) -> None:
            try:
                sig = inspect.signature(handler)
                if "session" in sig.parameters:
                    kwargs["session"] = session
                if inspect.isasyncgenfunction(handler):
                    seq = 0
                    async for chunk in handler(*args, **kwargs):
                        seq += 1
                        sent = await _safe_send(
                            rpc_stream_chunk_envelope(call_id=call_id, seq=seq, chunk=chunk)
                        )
                        if not sent:
                            break
                    await _safe_send(rpc_stream_end_envelope(call_id=call_id, cancelled=False))
                elif inspect.iscoroutinefunction(handler):
                    result = await handler(*args, **kwargs)
                    await _safe_send(rpc_result_envelope(call_id=call_id, value=result))
                else:
                    result = await anyio.to_thread.run_sync(
                        functools.partial(handler, *args, **kwargs)
                    )
                    await _safe_send(rpc_result_envelope(call_id=call_id, value=result))
            except asyncio.CancelledError:
                await _safe_send(rpc_stream_end_envelope(call_id=call_id, cancelled=True))
            except Exception as exc:  # noqa: BLE001
                logger.exception("Server RPC %s raised an error", fn_name)
                msg = (
                    f"{type(exc).__name__}: {exc}"
                    if app_config.debug
                    else "Server RPC execution failed."
                )
                await _safe_send(
                    rpc_error_envelope(
                        code=ErrorCode.HANDLER_ERROR,
                        message=msg,
                        call_id=call_id,
                    )
                )
            finally:
                active_tasks.pop(call_id, None)

        try:
            while True:
                raw_text = await websocket.receive_text()
                if len(raw_text.encode("utf-8")) > app_config.max_ws_bytes:
                    await _safe_send(
                        rpc_error_envelope(
                            code=ErrorCode.PAYLOAD_TOO_LARGE,
                            message="Incoming RPC frame exceeds max payload limit.",
                        )
                    )
                    continue

                try:
                    envelope = validate_rpc_client_envelope(json.loads(raw_text))
                except json.JSONDecodeError:
                    await _safe_send(
                        rpc_error_envelope(
                            code=ErrorCode.INVALID_ENVELOPE,
                            message="RPC message must be valid JSON.",
                        )
                    )
                    continue
                except ProtocolValidationError as exc:
                    await _safe_send(
                        rpc_error_envelope(
                            code=exc.code,
                            message=exc.message,
                            call_id=exc.request_id,
                        )
                    )
                    continue

                store.touch(session.session_id)
                msg_type = envelope["type"]
                if msg_type == "ping":
                    await _safe_send(rpc_pong_envelope(envelope.get("ts")))
                    continue

                call_id = str(envelope["call_id"])
                if msg_type == "rpc_cancel":
                    task = active_tasks.get(call_id)
                    if task is not None and not task.done():
                        task.cancel()
                    continue

                fn_name = str(envelope["fn"])
                handler = app_config.server_handlers.get(fn_name)
                if handler is None:
                    await _safe_send(
                        rpc_error_envelope(
                            code=ErrorCode.HANDLER_NOT_FOUND,
                            message=f"Server RPC function {fn_name!r} is not registered.",
                            call_id=call_id,
                        )
                    )
                    continue

                args = list(envelope.get("args", []))
                kwargs = dict(envelope.get("kwargs", {}))
                active_tasks[call_id] = asyncio.create_task(
                    _run_rpc_task(call_id, fn_name, handler, args, kwargs)
                )
        except WebSocketDisconnect:
            logger.debug("Pyodide RPC WebSocket disconnected for session %s", session.session_id)
        finally:
            ws_closed = True
            session._emit_fn = None
            for task in list(active_tasks.values()):
                if not task.done():
                    task.cancel()

    async def upload_file(request: Request) -> JSONResponse:
        origin = request.headers.get("origin")
        host = request.headers.get("host")
        if origin and not _is_origin_allowed(origin, host, app_config.allowed_origins):
            return JSONResponse({"error": "Origin not allowed"}, status_code=403)

        session_id = request.headers.get("x-pyfront-session-id") or request.query_params.get(
            "session_id", ""
        )
        token = request.headers.get("x-pyfront-session-token") or request.query_params.get(
            "token", ""
        )
        session = store.get(session_id)
        if session is None or not session.verify_token(token):
            return JSONResponse({"error": "Unauthorized or expired session"}, status_code=401)
        store.touch(session.session_id)

        raw_cl = request.headers.get("content-length")
        if raw_cl and raw_cl.isdigit() and int(raw_cl) > app_config.max_upload_bytes:
            return JSONResponse(
                {"error": f"Upload exceeds max limit ({app_config.max_upload_bytes} bytes)."},
                status_code=413,
            )

        chunks: list[bytes] = []
        total = 0
        async for chunk in request.stream():
            total += len(chunk)
            if total > app_config.max_upload_bytes:
                return JSONResponse(
                    {"error": f"Upload exceeds max limit ({app_config.max_upload_bytes} bytes)."},
                    status_code=413,
                )
            chunks.append(chunk)
        body = b"".join(chunks)

        raw_name = request.headers.get("x-pyfront-filename") or request.query_params.get(
            "filename", "upload.bin"
        )
        filename = Path(unquote(raw_name)).name or "upload.bin"
        content_type = request.headers.get(
            "x-pyfront-content-type",
            request.headers.get("content-type", "application/octet-stream"),
        )
        digest = hashlib.sha256(body).hexdigest()

        handler_key = request.query_params.get("handler", "default")
        upload_handler = app_config.upload_handlers.get(handler_key)
        handler_result: Any = None
        if upload_handler is not None:
            sig = inspect.signature(upload_handler)
            up_kwargs: dict[str, Any] = {
                "filename": filename,
                "content": body,
                "content_type": content_type,
                "sha256": digest,
                "size": len(body),
            }
            if "session" in sig.parameters:
                up_kwargs["session"] = session
            filtered = {k: v for k, v in up_kwargs.items() if k in sig.parameters}
            if inspect.iscoroutinefunction(upload_handler):
                handler_result = await upload_handler(**filtered)
            else:
                handler_result = await anyio.to_thread.run_sync(
                    functools.partial(upload_handler, **filtered)
                )

        return JSONResponse(
            {
                "ok": True,
                "file": {
                    "name": filename,
                    "size": len(body),
                    "content_type": content_type,
                    "sha256": digest,
                },
                "result": handler_result,
            },
            headers={"Cache-Control": "no-store"},
        )

    async def page_shell(request: Request) -> Response:
        req_path = "/" + str(request.path_params.get("path", "")).lstrip("/")
        if req_path.startswith("/_pyfront/"):
            return Response("Not Found", status_code=404)
        background_start = (
            pf_config.runtime.background_start
            if pf_config is not None
            else bool(getattr(app_config, "background_start", True))
        )
        service_worker = (
            pf_config.runtime.service_worker
            if pf_config is not None
            else bool(getattr(app_config, "service_worker", True))
        )
        html_doc = _render_pyodide_shell(
            title=app_config.title,
            theme=app_config.theme.mode,
            loading_title=app_config.loading_title,
            loading_message=app_config.loading_message,
            background_start=background_start,
            service_worker=service_worker,
        )
        return HTMLResponse(html_doc, headers=_PYODIDE_SECURITY_HEADERS)

    raw_assets_dir = getattr(app_config, "assets_dir", None)
    if raw_assets_dir is not None:
        _project_assets_dir = Path(raw_assets_dir).resolve()
    elif (search_root / "assets").is_dir():
        _project_assets_dir = (search_root / "assets").resolve()
    else:
        _project_assets_dir = (search_root.parent / "assets").resolve()

    async def serve_project_asset(request: Request) -> Response:
        rel_path = request.path_params.get("file_path", "").strip().lstrip("/")
        if not rel_path or ".." in rel_path.split("/"):
            return Response("Not Found", status_code=404)
        if any(part.startswith(".") for part in rel_path.split("/")):
            return Response("Not Found", status_code=404)
        target = (_project_assets_dir / rel_path).resolve()
        if not target.is_relative_to(_project_assets_dir) or not target.is_file():
            return Response("Not Found", status_code=404)
        if target.suffix.lower() not in _ALLOWED_PROJECT_ASSET_EXTS:
            return Response("Forbidden", status_code=403)
        ctype, _ = mimetypes.guess_type(target.name)
        headers = {
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-cache",
        }
        return Response(
            target.read_bytes(),
            media_type=ctype or "application/octet-stream",
            headers=headers,
        )

    routes = [
        Route("/_pyfront/health", health, methods=["GET"]),
        Route("/_pyfront/bootstrap", bootstrap, methods=["GET"]),
        Route("/_pyfront/client/bundle.json", client_bundle, methods=["GET"]),
        Route("/_pyfront/bridge/{name}", serve_bridge, methods=["GET"]),
        Route("/sw.js", serve_service_worker, methods=["GET"]),
        Route(f"/_pyfront/pyodide/{PYODIDE_VERSION}/{{path:path}}", serve_pyodide, methods=["GET"]),
        Route(f"/_pyfront/three/{THREE_VERSION}/{{path:path}}", serve_three, methods=["GET"]),
        Route("/_pyfront/packages/{version}/{file_name:path}", serve_package, methods=["GET"]),
        Route("/_pyfront/assets/{file_path:path}", serve_project_asset, methods=["GET"]),
        Route("/assets/{file_path:path}", serve_project_asset, methods=["GET"]),
        Route("/_pyfront/upload", upload_file, methods=["POST"]),
        WebSocketRoute("/_pyfront/rpc", rpc_ws),
        Route("/", page_shell, methods=["GET"]),
        Route("/{path:path}", page_shell, methods=["GET"]),
    ]
    starlette_app = Starlette(debug=app_config.debug, routes=routes)
    starlette_app.add_middleware(GZipMiddleware, minimum_size=256)
    return starlette_app
