# ADR-0010: Runtime Optimization & Browser Dependency Management (Phase G1 + G2)

- **Status:** Accepted
- **Date:** 2026-12-12
- **Related:** [ownership-contract.md](../architecture/ownership-contract.md), [python-frontend-runtime.md](../architecture/python-frontend-runtime.md), [performance-strategy.md](../architecture/performance-strategy.md)

---

## Context

1. **G1 (Startup Bottleneck):** Profiling Pyodide `314.0.8` showed `loadPyodide` CPU bootstrap (`_Py_Initialize` + stdlib zip setup) consuming `~2.9–3.8 s` on warm cached reloads even when HTTP transfer dropped to `< 40 kB`. Additionally, eager top-level Python imports (`router`, `forms`, `query`, `motion`) cost `~250 ms` on minimal applications.
2. **G2 (Browser Dependencies):** Developers need a declarative way to use Pyodide-compatible packages (`numpy`, `pydantic`, pure-Python wheels) in browser Python without bundling desktop/server wheels (`sqlalchemy`, `uvicorn`, native `win_amd64` wheels) or relying on a public CDN in offline/self-hosted deployments.

---

## Decisions

### 1. IndexedDB Pre-Boot Memory Snapshots + PEP 562 + Prefetch (G1)
- **Worker Prefetch:** `main.js` sends `{ type: "prefetch" }` immediately upon spawning `worker.js` before `/_pyfront/bootstrap` resolves, eliminating serial waterfall latency, alongside `<link rel="modulepreload">` for `pyodide.mjs`.
- **PEP 562 Lazy Client Exports:** `browser_runtime/client/__init__.py` lazy-loads optional submodules (`router`, `context`, `forms`, `query`, `motion`, `packages`) via `__getattr__` while preserving static `TYPE_CHECKING` imports (`pyimportMs`: `~259 ms -> ~106–110 ms`).
- **IndexedDB Snapshot Cache (`pyfront-runtime-v1`):** On first load (`snapshot_cache=True`), `worker.js` captures `pyodide.makeMemorySnapshot()` **after** importing `/app/pyfront/*` and **before** `loadPackage(...)` or user code runs (avoiding Hiwire reference serialization errors). On repeat visits, `_loadSnapshot` restores CPython + `/app/pyfront/*` in `~510 ms` (`Warm TTI`: **`~4.11 s -> ~0.85 s`**, `-79.4%`), with automatic fallback if IndexedDB or restore fails. User application files are always written fresh after snapshot restore so live reloads keep working.

### 2. Declarative `pyfront.toml` + `pyfront.lock.json` + Offline Wheel Cache (G2)
- **Configuration (`pyfront.toml`):** Separates `[app]`, `[runtime]` (`python`, `engine="pyodide"`, pinned `version="314.0.8"`, `snapshot_cache`, `cdn_fallback=False`), `[client]` (`dependencies`, `preload`, optional local `wheelhouse`), and `[server]` (`dependencies`). Server-only packages (`sqlalchemy`, `starlette`, `uvicorn`, `psycopg2`, etc.) are rejected in `[client].dependencies`.
- **Compatibility Resolver & Minimal Lock Payload:** `deps/resolver.py` validates version constraints and transitive dependencies against pinned `pyodide-lock.json` and local wheelhouse platform tags (rejecting native non-`wasm32` / non-pure-Python wheels cleanly), writing deterministic `pyfront.lock.json` and passing a **minimal filtered `lockFileContents`** to `loadPyodide`.
- **Self-Hosted Verified Cache:** `pyfront deps fetch` caches SHA-256-verified `.whl`/`.zip` files under `.pyfront/packages/<version>/`, served immutably at `/_pyfront/packages/<version>/<file_name>`.
- **AST Boundary Enforcement:** `boundary.py` unlocks only the resolved `imports` from locked client dependencies while rejecting undeclared third-party imports and server secrets.

---

## Measured Trade-offs & Consequences

- **Positive:** Warm interactive reload dropped from `4,112.52 ms` to **`794.37 ms`** (`41.62 kB` wire, `snapshotHit=true`), `pyfront.toml` dependencies install offline cleanly in Chromium, and incompatible native/server dependencies fail fast at lock/build time.
- **Cold Characteristics:** Cold TTI measured **`4,926.53 ms`** (`6,240.43 kB` wire, `shell_visible_ms=57.75 ms`, `pyimportMs=89.7 ms`); `_makeSnapshot` writes the `~30 MB` snapshot to IndexedDB asynchronously and can be toggled via `runtime.snapshot_cache = false` / `App(..., snapshot_cache=False)`.
