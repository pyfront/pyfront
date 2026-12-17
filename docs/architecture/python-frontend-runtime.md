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

1. **Shell before runtime readiness:** `GET /` serves the HTML5 shell with `#pf-shell-loader` before Pyodide initialization completes (`not_started` -> `downloading` -> `initializing` -> `ready` | `failed`).
2. **Modular Pyodide Asset Resolution (`assets.py`):** Pyodide `314.0.8` is **not** bundled into the `46.3 kB` wheel. `resolve_pyodide_dir()` checks `pyodide_dir=...`, `.pyfront/runtime/pyodide/314.0.8`, or `experiments/browser-python/node_modules/pyodide` and serves assets with explicit `.wasm`/`.mjs` MIME types and `Cache-Control: public, max-age=31536000, immutable`.
3. **AST Execution Boundary Enforcement (`boundary.py`):** Before serving `/_pyfront/client/bundle.json`, `validate_client_source()` rejects server-only modules (`sqlite3`, `sqlalchemy`, `starlette`, `pyfront.server`, etc.), `os.environ`/`os.getenv`, and `@app.server` decorators inside client modules with `ExecutionBoundaryError`.
4. **Steady-State Interaction:** Local UI events stay inside the Pyodide Web Worker; `@app.server` calls use WebSocket `/_pyfront/rpc` (`v: 2`).

## 3. Centralized Browser Runtime Lifecycle

The framework uses one main-thread bridge and one reusable Web Worker per application instance. The lifecycle is:

`not_started -> downloading -> initializing -> ready`

Failure is reported as `failed`. Initialization uses a shared promise, so concurrent callers cannot create duplicate workers.

Applications can observe the browser runtime without owning a loader:

```javascript
const runtime = window.__PYFRONT_RUNTIME__;
const unsubscribe = runtime.subscribe((event) => {
  console.log(event.state, event.detail);
});

await runtime.ensureReady();
```

The browser API also provides `status`, `lifecycle`, `isMounted()`, `hasWorker()`, `retry()`, `dispose()`, `diagnostics()`, `getTelemetry()`, and `workerStartCount`. Lifecycle changes also dispatch `pyfront:lifecycle` with `{ state, rawState, detail }`. Concurrent readiness calls share one initialization. `retry()` starts a new attempt after failure; `dispose()` terminates the worker and allows a later `ensureReady()` to start a new one.

`App(background_start=True, service_worker=True)` is the Python default. Set `background_start=False` to wait for `ensureReady()`; set `service_worker=False` to disable framework runtime asset caching. These settings can also be declared in `pyfront.toml` with `[runtime].background_start` and `[runtime].service_worker`.

The Service Worker stores runtime assets in a versioned Cache Storage entry. Cached responses are checked for valid content, and corrupt entries are evicted in favor of a network response. Cache misses and storage write failures fall back to the network. A browser restart can reuse cached downloads, but the live Pyodide interpreter is session-local and initializes again.

### Browser requirements and troubleshooting

Service Workers require a secure context (HTTPS, or localhost for development). If Service Worker registration or Cache Storage is unavailable, the application can still load runtime assets from the server without persistent asset caching. Browser storage quotas and eviction policies apply; disabling caching with `service_worker=False` can help isolate cache-related issues.

Inspect `window.__PYFRONT_RUNTIME__.lifecycle` and `diagnostics()` when startup fails. Call `ensureReady()` to wait for startup and `retry()` after a reported failure. A new browser session requires a new interpreter initialization even when all runtime files are cached.
