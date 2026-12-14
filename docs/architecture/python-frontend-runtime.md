# Python Frontend Runtime Architecture (Phase D Implemented)

**Status:** Implemented (`runtime="pyodide"`) alongside Legacy SolidJS (`runtime="legacy"`). See [ADR-0007](../decisions/ADR-0007-browser-python-runtime.md) & [ADR-0009](../decisions/ADR-0009-browser-interop.md).

---

## 1. Execution Layer Breakdown (Actual Implementation)

| Layer | Technology & Files | Runs Where | Visibility to User |
|---|---|---|---|
| **Frontend App & UI Logic** | Pyodide `314.0.8` + `packages/python/pyfront/browser_runtime/client/` (`reactive.py`, `components.py`, `vdom.py`, `browser.py`, `rpc.py`, `bootstrap.py`) | Browser Web Worker | **Developer writes Python here** (`pf.state`, `pf.computed`, `pf.effect`, `pf.Page`..`Show`, `pf.browser`, `await pf.rpc(...)`) |
| **Backend Business Logic** | CPython `3.11+` + Starlette + Uvicorn (`browser_runtime/server.py`, `boundary.py`, `assets.py`, `server/session.py`) | Python ASGI Server | **Developer writes Python here** (`@app.server`, `Session`, DB, ML, auth) |
| **Internal Browser Interop** | `browser_runtime/bridge/main.js` (`5.32 kB` gzip) + `worker.js` (`1.38 kB` gzip) | Browser Main Thread <-> Worker (`postMessage`) | **Internal infrastructure only** |
| **Native Rendering & Styling** | Native DOM (`textContent` only) + `bridge/styles.css` (`1.88 kB` gzip) | Browser Main Thread | **Browser-owned** (`requestAnimationFrame` batched patches, central event delegation) |

---

## 2. Boot, Lifecycle & Self-Hosted Packaging

1. **Immediate First Paint (`45.07 ms` measured):** `GET /` serves the HTML5 shell with `#pf-shell-loader` (`not_initialized` -> `downloading` -> `initializing` -> `ready` | `failed` with working Retry button).
2. **Modular Pyodide Asset Resolution (`assets.py`):** Pyodide `314.0.8` is **not** bundled into the `46.3 kB` wheel. `resolve_pyodide_dir()` checks `pyodide_dir=...`, `.pyfront/runtime/pyodide/314.0.8`, or `experiments/browser-python/node_modules/pyodide` and serves assets with explicit `.wasm`/`.mjs` MIME types and `Cache-Control: public, max-age=31536000, immutable`.
3. **AST Execution Boundary Enforcement (`boundary.py`):** Before serving `/_pyfront/client/bundle.json`, `validate_client_source()` rejects server-only modules (`sqlite3`, `sqlalchemy`, `starlette`, `pyfront.server`, etc.), `os.environ`/`os.getenv`, and `@app.server` decorators inside client modules with `ExecutionBoundaryError`.
4. **Steady-State Interaction:** Local UI events stay inside the Pyodide Web Worker (`0` backend requests, `16.6 ms` median rAF-batched DOM patch); `@app.server` calls use WebSocket `/_pyfront/rpc` (`v: 2`).
