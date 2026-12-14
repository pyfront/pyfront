# PyFront Runtime Reliability, Snapshots & Crash Recovery

## Runtime Lifecycle States

`bridge/main.js` and `bridge/worker.js` emit explicit, observable lifecycle states reflected in both `#pf-lifecycle-status` and `window.__PYFRONT_RUNTIME__.diagnostics()`:

1. `not_initialized` — initial page boot state.
2. `downloading` — fetching `/_pyfront/bootstrap`, `pyodide.mjs`, and `/_pyfront/client/bundle.json` in parallel.
3. `restoring_snapshot` — warm reload found a valid schema-checked snapshot in IndexedDB.
4. `initializing` — cold WebAssembly CPython startup (`loadPyodide`).
5. `loading_application` — mounting user Python components in Worker MEMFS.
6. `ready` — initial DOM mount complete and interactive.
7. `recovering` — bounded automatic Worker restart triggered after a post-ready crash.
8. `failed` — fatal initialization failure or exceeded recovery budget; displays `#pf-runtime-error` with manual Retry button.

## IndexedDB Memory Snapshot Hardening

Snapshots in `pyfront-runtime-v1 / snapshots` wrap the Wasm memory `ArrayBuffer` in a validated envelope:

- `magic`: `"PF_SNAP_V1"`, `version`: `1`.
- `runtimeHash`: exact bundle/runtime digest match.
- `byteLength`: checked against `buffer.byteLength` and minimum valid threshold.
- **Corruption handling:** Invalid, mismatched, or truncated entries are deleted automatically before falling back cleanly to standard cold initialization.
- **Quota handling:** `QuotaExceededError` prunes stale snapshot keys for prior hashes/versions and retries once without failing boot.

## Bounded Worker Crash Recovery

Unexpected `ErrorEvent` failures occurring after a worker reaches `ready` trigger automatic restart cleanly via `startRuntime(true)` up to `maxRecoveries = 2`, preventing infinite restart loops while preserving browser storage (`pf_*` keys) and current URL path. Consecutive crashes beyond the budget halt cleanly at `#pf-runtime-error`.

## Memory & Resource Cleanup

- Emscripten `PyProxy` handles in `worker.js` and `bootstrap.py` (`destroyProxies()`, temporary binary transfer proxies) are explicitly destroyed on worker re-initialization or binary read completion.
- Component unmount disposes reactive `Scope` trees, clears `_MOUNTED_VNODE_IDS`, disconnects DOM `ResizeObserver` / `IntersectionObserver` / window listeners, cancels pending timers, and revokes tracked `blob:` preview URLs.
