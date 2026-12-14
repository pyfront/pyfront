"""Shared Starlette ASGI server for Phase B browser-Python prototypes and benchmarks."""

from __future__ import annotations

import mimetypes
import os
import sys
from pathlib import Path

mimetypes.add_type("application/javascript", ".mjs")
mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("application/wasm", ".wasm")

from starlette.applications import Starlette
from starlette.middleware.gzip import GZipMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parents[1]
NODE_MODULES = ROOT / "node_modules"

_SESSION_CALLS: dict[str, int] = {}
_WIRE_LOG: list[dict[str, object]] = []


class WireByteTrackerMiddleware:
    """ASGI middleware measuring actual compressed HTTP bytes sent on the wire."""

    def __init__(self, asgi_app: object) -> None:
        self.app = asgi_app

    async def __call__(self, scope: dict, receive: object, send: object) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)  # type: ignore[misc]
            return
        path = str(scope.get("path", ""))
        if path.startswith("/_bench") or path.startswith("/api/") or path == "/health":
            await self.app(scope, receive, send)  # type: ignore[misc]
            return

        status_code = 200
        wire_bytes = 0
        content_encoding = ""

        async def tracked_send(message: dict) -> None:
            nonlocal status_code, wire_bytes, content_encoding
            if message["type"] == "http.response.start":
                status_code = int(message.get("status", 200))
                for k, v in message.get("headers", []):
                    if k.lower() == b"content-encoding":
                        content_encoding = v.decode("latin1")
            elif message["type"] == "http.response.body":
                wire_bytes += len(message.get("body", b""))
            await send(message)  # type: ignore[misc]

        await self.app(scope, receive, tracked_send)  # type: ignore[misc]
        if status_code == 200:
            _WIRE_LOG.append(
                {
                    "path": path,
                    "wire_bytes": wire_bytes,
                    "encoding": content_encoding or "identity",
                }
            )


async def bench_reset(_request: Request) -> JSONResponse:
    _WIRE_LOG.clear()
    return JSONResponse({"ok": True})


async def bench_net(_request: Request) -> JSONResponse:
    return JSONResponse({"requests": list(_WIRE_LOG)})


class CachedStaticFiles(StaticFiles):
    """StaticFiles adding immutable/cache headers for runtime binaries."""

    def __init__(self, *args: object, cache_control: str, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)  # type: ignore[arg-type]
        self._cache_control = cache_control

    async def get_response(self, path: str, scope: dict) -> Response:  # type: ignore[override]
        response = await super().get_response(path, scope)
        if response.status_code == 200:
            response.headers["Cache-Control"] = self._cache_control
            if path.endswith(".mjs") or path.endswith(".js"):
                response.headers["content-type"] = "application/javascript; charset=utf-8"
            elif path.endswith(".wasm"):
                response.headers["content-type"] = "application/wasm"
        return response


async def health(_request: Request) -> JSONResponse:
    return JSONResponse({"status": "ok", "backend_pid": os.getpid()})


async def api_greet(request: Request) -> JSONResponse:
    body = await request.json()
    session_id = request.headers.get("x-demo-session", "default")
    _SESSION_CALLS[session_id] = _SESSION_CALLS.get(session_id, 0) + 1
    calls = _SESSION_CALLS[session_id]
    name = str(body.get("name", "")).strip() or "Developer"
    count = int(body.get("count", 0))
    return JSONResponse(
        {
            "message": f"Backend CPython greeted {name} (count={count}, calls={calls})",
            "backend_python": sys.version.split()[0],
            "backend_pid": os.getpid(),
            "session_calls": calls,
        },
        headers={"Cache-Control": "no-store"},
    )


async def page_file(file_path: Path) -> FileResponse:
    return FileResponse(file_path, headers={"Cache-Control": "no-cache"})


async def pyodide_main(_request: Request) -> FileResponse:
    return await page_file(ROOT / "pyodide" / "main-thread.html")


async def pyodide_worker(_request: Request) -> FileResponse:
    return await page_file(ROOT / "pyodide" / "worker.html")


async def micropython_main(_request: Request) -> FileResponse:
    return await page_file(ROOT / "micropython" / "main-thread.html")


async def micropython_worker(_request: Request) -> FileResponse:
    return await page_file(ROOT / "micropython" / "worker.html")


async def transcrypt_page(_request: Request) -> FileResponse:
    return await page_file(ROOT / "transcrypt" / "index.html")


routes = [
    Route("/health", health, methods=["GET"]),
    Route("/_bench/reset", bench_reset, methods=["POST"]),
    Route("/_bench/net", bench_net, methods=["GET"]),
    Route("/api/greet", api_greet, methods=["POST"]),
    Route("/pyodide/main", pyodide_main, methods=["GET"]),
    Route("/pyodide/worker", pyodide_worker, methods=["GET"]),
    Route("/micropython/main", micropython_main, methods=["GET"]),
    Route("/micropython/worker", micropython_worker, methods=["GET"]),
    Route("/transcrypt/", transcrypt_page, methods=["GET"]),
    Mount(
        "/shared",
        app=CachedStaticFiles(directory=str(ROOT / "shared-demo"), cache_control="no-cache"),
    ),
    Mount(
        "/pyodide/src",
        app=CachedStaticFiles(directory=str(ROOT / "pyodide"), cache_control="no-cache"),
    ),
    Mount(
        "/micropython/src",
        app=CachedStaticFiles(directory=str(ROOT / "micropython"), cache_control="no-cache"),
    ),
    Mount(
        "/transcrypt/src",
        app=CachedStaticFiles(directory=str(ROOT / "transcrypt"), cache_control="no-cache"),
    ),
    Mount(
        "/runtime/pyodide",
        app=CachedStaticFiles(
            directory=str(NODE_MODULES / "pyodide"),
            cache_control="public, max-age=3600",
        ),
    ),
    Mount(
        "/runtime/micropython",
        app=CachedStaticFiles(
            directory=str(NODE_MODULES / "@micropython" / "micropython-webassembly-pyscript"),
            cache_control="public, max-age=3600",
        ),
    ),
]

_inner_app = Starlette(routes=routes)
_inner_app.add_middleware(GZipMiddleware, minimum_size=256)
app = WireByteTrackerMiddleware(_inner_app)

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8011, log_level="warning")
