"""PyFront App entry point, page registry, and server RPC registry."""

from __future__ import annotations

import warnings
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import uvicorn

from pyfront.browser_runtime.server import build_pyodide_asgi_app
from pyfront.core.element import Element
from pyfront.server.asgi import build_asgi_app
from pyfront.styling.theme import Theme

if TYPE_CHECKING:
    from starlette.applications import Starlette

    from pyfront.server.session import SessionStore

RuntimeMode = Literal["legacy", "pyodide"]


class App:
    """Primary PyFront application object supporting legacy SolidJS or Pyodide runtime."""

    def __init__(
        self,
        *,
        title: str = "PyFront App",
        theme: Theme | None = None,
        debug: bool = False,
        allowed_origins: list[str] | None = None,
        session_ttl_seconds: float = 1800.0,
        max_ws_bytes: int = 1_048_576,
        max_upload_bytes: int = 10_485_760,
        runtime: RuntimeMode = "pyodide",
        client_file: str | Path | None = None,
        client_files: Sequence[str | Path] = (),
        client_entry_fn: str = "home",
        pyodide_dir: str | Path | None = None,
        three_dir: str | Path | None = None,
        assets_dir: str | Path | None = None,
        server_only_modules: Sequence[str] = (),
        pyfront_toml: str | Path | None = None,
        snapshot_cache: bool = True,
        background_start: bool = True,
        service_worker: bool = True,
        loading_title: str = "Loading PyFront...",
        loading_message: str = "Starting Python WebAssembly runtime...",
    ) -> None:
        self.title = title
        self.theme = theme or Theme()
        self.debug = debug
        self.allowed_origins = allowed_origins
        self.session_ttl_seconds = session_ttl_seconds
        self.max_ws_bytes = max_ws_bytes
        self.max_upload_bytes = max_upload_bytes
        self.runtime: RuntimeMode = runtime
        self.client_file = client_file
        self.client_files = tuple(client_files)
        self.client_entry_fn = client_entry_fn
        self.pyodide_dir = pyodide_dir
        self.three_dir = three_dir
        self.assets_dir = assets_dir
        self.server_only_modules = tuple(server_only_modules)
        self.pyfront_toml = pyfront_toml
        self.snapshot_cache = snapshot_cache
        self.background_start = background_start
        self.service_worker = service_worker
        self.loading_title = loading_title
        self.loading_message = loading_message
        self.pages: dict[str, Callable[[], Element]] = {}
        self.server_handlers: dict[str, Callable[..., Any]] = {}
        self.upload_handlers: dict[str, Callable[..., Any]] = {}
        self._asgi: Starlette | None = None

    def page(self, path: str = "/") -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        """Register a Python component function at a URL route."""
        normalized = path if path.startswith("/") else f"/{path}"

        def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
            self.pages[normalized] = fn
            self._asgi = None
            return fn

        return decorator

    def server(
        self, name: str | Callable[..., Any] | None = None
    ) -> Callable[..., Any]:
        """Register a server-side Python RPC handler (`@app.server` or `@app.server('name')`)."""
        if callable(name):
            fn = name
            self.server_handlers[fn.__name__] = fn
            self._asgi = None
            return fn

        def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
            rpc_name = name or fn.__name__
            self.server_handlers[rpc_name] = fn
            self._asgi = None
            return fn

        return decorator

    def upload(
        self, name: str | Callable[..., Any] | None = None
    ) -> Callable[..., Any]:
        """Register a server-side binary/multipart file upload handler (`@app.upload`)."""
        if callable(name):
            fn = name
            self.upload_handlers["default"] = fn
            self.upload_handlers[fn.__name__] = fn
            self._asgi = None
            return fn

        def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
            key = (name or "default").lstrip("/") or "default"
            self.upload_handlers[key] = fn
            self._asgi = None
            return fn

        return decorator

    def build_asgi(self, *, session_store: SessionStore | None = None) -> Starlette:
        """Build a fresh Starlette ASGI app for the configured runtime."""
        if self.runtime == "legacy":
            warnings.warn(
                "PyFront `runtime='legacy'` (SolidJS AST renderer) is deprecated and archived; "
                "use the default Pyodide Web Worker runtime.",
                DeprecationWarning,
                stacklevel=2,
            )
            return build_asgi_app(self, session_store=session_store)
        return build_pyodide_asgi_app(self, session_store=session_store)

    @property
    def asgi_app(self) -> Starlette:
        """Cached Starlette ASGI application instance."""
        if self._asgi is None:
            self._asgi = self.build_asgi()
        return self._asgi

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        """ASGI 3 entry point delegating to `self.asgi_app`."""
        await self.asgi_app(scope, receive, send)

    def run(
        self,
        *,
        host: str = "127.0.0.1",
        port: int = 8000,
        reload: bool = False,
    ) -> None:
        """Start the local Uvicorn ASGI server."""
        uvicorn.run(
            self.asgi_app,
            host=host,
            port=port,
            reload=reload,
            log_level="debug" if self.debug else "info",
        )
