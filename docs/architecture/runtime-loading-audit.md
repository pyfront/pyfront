# Runtime Loading Audit and Upgrade

## Framework baseline

PyFront already provided a Pyodide 314.0.8 module-worker runtime, HTTP immutable asset serving, a single main-thread DOM bridge, WebSocket RPC, route bootstrap, IndexedDB CPython snapshot caching, worker crash recovery, and telemetry. Initialization was eager in `main.js`, and worker creation was not guarded by a shared public initialization promise.

## Website improvements identified

The reference website demonstrated framework-level non-blocking startup, normalized lifecycle events, shared `ensureReady()` semantics, Service Worker caching of pinned Pyodide and Three.js assets, graceful cache quota handling, and visible retry only for consumers that need runtime interaction. It also separated SSR shell readiness from browser runtime readiness.

## Framework integration

The framework now:

- Starts Pyodide in the background by default.
- Shares one startup promise and reuses one worker.
- Normalizes lifecycle states and dispatches `pyfront:lifecycle`.
- Provides `ensureReady()`, `ensureStarted()`, `subscribe()`, `retry()`, `dispose()`, worker diagnostics, and worker start counts.
- Registers a versioned runtime Service Worker at `/sw.js` unless disabled.
- Validates and evicts corrupt runtime cache entries, removes obsolete PyFront runtime caches, falls back to network downloads, and tolerates Cache Storage quota failures.
- Supports `App(background_start=..., service_worker=...)` and matching `pyfront.toml` `[runtime]` keys.

The official website remains only a reference implementation; its patched code was not copied into the framework.

## Compatibility

Legacy `runtime="legacy"` remains unchanged. Existing Pyodide applications remain compatible; `background_start=True` changes initial startup timing intentionally, while runtime APIs and worker execution semantics remain intact. Browser asset caching never persists the live interpreter; a new browser session creates a new WebAssembly/CPython instance.
