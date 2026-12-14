# Legacy SolidJS Renderer (Archived Reference)

**Status:** Deprecated / Archived (`runtime="legacy"`)\
**Default Active Runtime:** Pyodide `314.0.8` Web Worker (`runtime="pyodide"`)

Following completion of Phase E (verified `pyfront runtime fetch`, SHA-512/SHA-256 verification, recursive client import discovery, Python 3.11/3.14 compatibility parity, security hardening, and clean outside-repository wheel installation + Chromium E2E), the Phase 1 TypeScript/SolidJS AST renderer (`packages/frontend/` and `pyfront/server/asgi.py`) has been retired from the default `pf.App(...)` execution path.

- `pf.App(client_file=...)` now defaults to `runtime="pyodide"`.
- `runtime="legacy"` remains temporarily opt-in (emitting a `DeprecationWarning`) solely for comparative baseline testing (`tests/python/`, `tests/e2e/`, `examples/hello-world/`) and will be removed in a future release.
