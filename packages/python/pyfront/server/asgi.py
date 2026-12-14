"""Starlette ASGI application factory for PyFront."""

from __future__ import annotations

import html
import inspect
import json
import logging
import mimetypes
from collections.abc import Callable
from functools import lru_cache
from importlib import resources
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

import anyio
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response
from starlette.routing import Route, WebSocketRoute
from starlette.websockets import WebSocket, WebSocketDisconnect

from pyfront.core.element import Element, compile_tree
from pyfront.protocol.messages import (
    ErrorCode,
    ProtocolValidationError,
    bootstrap_envelope,
    error_envelope,
    patch_envelope,
    pong_envelope,
    validate_client_envelope,
)
from pyfront.reactive.signals import render_scope
from pyfront.server.session import (
    EventContext,
    EventPayload,
    InMemorySessionStore,
    SessionStore,
)

if TYPE_CHECKING:
    from pyfront.core.app import App

logger = logging.getLogger("pyfront.server")

_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Content-Security-Policy": (
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self' 'unsafe-inline'; "
        "connect-src 'self' ws: wss:; "
        "img-src 'self' data: blob:; "
        "object-src 'none'; "
        "base-uri 'self';"
    ),
}


@lru_cache(maxsize=1)
def _load_asset_manifest() -> tuple[str, list[str]]:
    """Resolve built JS entrypoint and CSS files from pyfront.assets/.vite/manifest.json."""
    try:
        assets_root = resources.files("pyfront").joinpath("assets")
        manifest_file = assets_root.joinpath(".vite", "manifest.json")
        raw = manifest_file.read_text(encoding="utf-8")
        manifest: dict[str, Any] = json.loads(raw)
        entry = manifest.get("src/index.tsx")
        if not isinstance(entry, dict) or "file" not in entry:
            raise KeyError("Missing 'src/index.tsx' entry in Vite manifest.")
        js_file = str(entry["file"])
        css_files = [str(c) for c in entry.get("css", [])]
        return js_file, css_files
    except (FileNotFoundError, ModuleNotFoundError, KeyError, json.JSONDecodeError) as exc:
        logger.debug("Frontend manifest unavailable: %s", exc)
        return "", []


def _read_asset_bytes(rel_path: str) -> tuple[bytes, str] | None:
    """Safely read a bundled asset from pyfront.assets without allowing path traversal."""
    clean = rel_path.strip("/")
    if not clean or ".." in Path(clean).parts or "\\" in clean:
        return None
    try:
        target = resources.files("pyfront").joinpath("assets")
        for part in clean.split("/"):
            if not part or part in (".", ".."):
                return None
            target = target.joinpath(part)
        if not target.is_file():
            return None
        data = target.read_bytes()
    except (FileNotFoundError, ModuleNotFoundError, OSError):
        return None

    content_type, _ = mimetypes.guess_type(clean)
    if clean.endswith(".js"):
        content_type = "application/javascript; charset=utf-8"
    elif clean.endswith(".css"):
        content_type = "text/css; charset=utf-8"
    elif clean.endswith(".json"):
        content_type = "application/json; charset=utf-8"
    return data, content_type or "application/octet-stream"


def _is_origin_allowed(
    origin: str | None, host_header: str | None, allowed: list[str] | None
) -> bool:
    if allowed is not None:
        return origin in allowed
    if not origin:
        # Allow non-browser test clients / CLI callers without Origin header,
        # while browsers always send Origin on WS handshakes.
        return True
    parsed = urlparse(origin)
    if not parsed.netloc:
        return False
    if host_header is None:
        return parsed.hostname in ("localhost", "127.0.0.1", "::1")
    return parsed.netloc.lower() == host_header.lower()


def _render_html_shell(*, title: str, theme: str, js_file: str, css_files: list[str]) -> str:
    safe_title = html.escape(title, quote=True)
    safe_theme = "dark" if theme == "dark" else "light"
    css_links = "\n    ".join(
        f'<link rel="stylesheet" href="/_pyfront/assets/{html.escape(c, quote=True)}">'
        for c in css_files
    )
    script_tag = (
        f'<script type="module" src="/_pyfront/assets/{html.escape(js_file, quote=True)}"></script>'
        if js_file
        else '<p style="padding:1rem;font-family:sans-serif;">PyFront frontend bundle not built. '
        'Run npm run build in packages/frontend.</p>'
    )
    return f"""<!doctype html>
<html lang="en" data-pf-theme="{safe_theme}">
  <head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <meta name="pf-bootstrap" content="/_pyfront/bootstrap">
    <title>{safe_title}</title>
    {css_links}
  </head>
  <body>
    <div id="pf-root"></div>
    {script_tag}
  </body>
</html>
"""


def build_asgi_app(
    app_config: App,
    *,
    session_store: SessionStore | None = None,
) -> Starlette:
    """Create the Starlette ASGI app serving PyFront pages, assets, bootstrap, and WS."""
    store: SessionStore = session_store or InMemorySessionStore(
        ttl_seconds=app_config.session_ttl_seconds
    )

    def _render_page_for_path(
        path: str,
    ) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], str]:
        page_fn: Callable[[], Element] | None = app_config.pages.get(path)
        if page_fn is None:
            raise KeyError(path)
        with render_scope() as scope:
            root_el = page_fn()
            tree_dict, handlers = compile_tree(root_el)
            title = str(tree_dict.get("props", {}).get("title") or app_config.title)
            return tree_dict, handlers, scope.signals, title

    async def health(_request: Request) -> JSONResponse:
        return JSONResponse({"status": "ok", "version": 1})

    async def serve_asset(request: Request) -> Response:
        rel_path = request.path_params.get("path", "")
        asset = _read_asset_bytes(str(rel_path))
        if asset is None:
            return Response("Not Found", status_code=404)
        data, content_type = asset
        headers = {"Cache-Control": "public, max-age=31536000, immutable"}
        if "/chunks/" not in f"/{rel_path}":
            headers["Cache-Control"] = "no-cache"
        return Response(content=data, media_type=content_type, headers=headers)

    async def bootstrap(request: Request) -> JSONResponse:
        path = request.query_params.get("path", "/") or "/"
        try:
            tree_dict, handlers, signals, title = _render_page_for_path(path)
        except KeyError:
            return JSONResponse(
                {"error": "Page not found", "path": path},
                status_code=404,
                headers={"Cache-Control": "no-store"},
            )

        session = store.create(path=path, handlers=handlers, signals=signals)
        payload = bootstrap_envelope(
            session_id=session.session_id,
            session_token=session.session_token,
            path=path,
            title=title,
            theme=app_config.theme.mode,
            theme_tokens=app_config.theme.validated_tokens(),
            signals=signals,
            tree=tree_dict,
        )
        return JSONResponse(payload, headers={"Cache-Control": "no-store"})

    async def ws_endpoint(websocket: WebSocket) -> None:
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
                error_envelope(
                    code=ErrorCode.SESSION_EXPIRED
                    if session is None
                    else ErrorCode.UNAUTHORIZED,
                    message="Session invalid or expired.",
                    recoverable=True,
                )
            )
            await websocket.close(code=1008, reason="Unauthorized session")
            return

        await websocket.accept()
        store.touch(session.session_id)

        async def send_msg(msg: dict[str, Any]) -> None:
            await websocket.send_json(msg)

        try:
            while True:
                raw_text = await websocket.receive_text()
                if len(raw_text.encode("utf-8")) > app_config.max_ws_bytes:
                    await send_msg(
                        error_envelope(
                            code=ErrorCode.PAYLOAD_TOO_LARGE,
                            message="Incoming WebSocket frame exceeds max payload limit.",
                            recoverable=True,
                        )
                    )
                    continue

                try:
                    raw_obj = json.loads(raw_text)
                    envelope = validate_client_envelope(raw_obj)
                except json.JSONDecodeError:
                    await send_msg(
                        error_envelope(
                            code=ErrorCode.INVALID_ENVELOPE,
                            message="Message must be valid JSON.",
                        )
                    )
                    continue
                except ProtocolValidationError as exc:
                    await send_msg(
                        error_envelope(
                            code=exc.code,
                            message=exc.message,
                            request_id=exc.request_id,
                        )
                    )
                    continue

                store.touch(session.session_id)

                if envelope["type"] == "ping":
                    await send_msg(pong_envelope(envelope.get("ts")))
                    continue

                request_id = envelope.get("request_id")
                handler_id = envelope["handler_id"]
                server_action = session.handlers.get(handler_id)
                if server_action is None:
                    await send_msg(
                        error_envelope(
                            code=ErrorCode.HANDLER_NOT_FOUND,
                            message="Callback handler not registered for this session.",
                            request_id=request_id,
                        )
                    )
                    continue

                raw_event = envelope.get("event", {})
                event_payload = EventPayload(
                    name=str(raw_event.get("name", "event")),
                    target_id=str(raw_event.get("target_id", "")),
                    value=raw_event.get("value"),
                )
                client_signals: dict[str, Any] = dict(session.signals)
                incoming_signals = envelope.get("signals", {})
                for key in server_action.read:
                    if key in incoming_signals:
                        client_signals[key] = incoming_signals[key]
                # Also merge any explicitly provided signals for callbacks without `read`
                if not server_action.read:
                    client_signals.update(incoming_signals)

                ctx = EventContext(
                    session=session,
                    signals=client_signals,
                    event=event_payload,
                    request_id=request_id,
                    sender=send_msg,
                )

                try:
                    fn = server_action.handler
                    if inspect.iscoroutinefunction(fn):
                        await fn(ctx)
                    else:
                        await anyio.to_thread.run_sync(fn, ctx)
                    ops = ctx.drain_ops()
                    if ops:
                        await send_msg(patch_envelope(ops, request_id=request_id))
                except Exception as exc:  # noqa: BLE001
                    logger.exception("Server handler %s raised an error", handler_id)
                    err_msg = (
                        f"{type(exc).__name__}: {exc}"
                        if app_config.debug
                        else "An unexpected server error occurred."
                    )
                    await send_msg(
                        error_envelope(
                            code=ErrorCode.HANDLER_ERROR,
                            message=err_msg,
                            request_id=request_id,
                        )
                    )
        except WebSocketDisconnect:
            logger.debug("WebSocket disconnected for session %s", session.session_id)

    async def page_shell(request: Request) -> Response:
        req_path = "/" + str(request.path_params.get("path", "")).lstrip("/")
        if req_path not in app_config.pages:
            return HTMLResponse(
                "<!doctype html><html><body><h1>404 — Page Not Found</h1></body></html>",
                status_code=404,
                headers=_SECURITY_HEADERS,
            )
        js_file, css_files = _load_asset_manifest()
        html_doc = _render_html_shell(
            title=app_config.title,
            theme=app_config.theme.mode,
            js_file=js_file,
            css_files=css_files,
        )
        return HTMLResponse(html_doc, headers=_SECURITY_HEADERS)

    routes = [
        Route("/_pyfront/health", health, methods=["GET"]),
        Route("/_pyfront/bootstrap", bootstrap, methods=["GET"]),
        Route("/_pyfront/assets/{path:path}", serve_asset, methods=["GET"]),
        WebSocketRoute("/_pyfront/ws", ws_endpoint),
        Route("/", page_shell, methods=["GET"]),
        Route("/{path:path}", page_shell, methods=["GET"]),
    ]
    return Starlette(debug=app_config.debug, routes=routes)
