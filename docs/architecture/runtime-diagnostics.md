# PyFront Runtime Diagnostics & Profiling

PyFront provides built-in CLI and runtime inspection tools so developers never have to manually inspect raw Web Worker payloads or Pyodide internals.

## `pyfront doctor [--config ...] [--pyodide-dir ...] [--target app:app] [--json]`

Implemented in `pyfront/cli/doctor.py`, running real filesystem, SHA-256 checksum, lockfile, cache, and AST boundary checks:

- **Python environment** (requires Python 3.11+) and **PyFront version**.
- **Bridge assets** (`main.js`, `worker.js`, `styles.css`).
- **Self-hosted Pyodide 314.0.8** asset resolution and SHA-256 verification.
- **`pyfront.toml` configuration**, **`pyfront.lock.json`**, and offline **`verify_client_packages`** verification.
- **Client/server boundary audit** across declared `client_entry` or `--target` application modules.
- **Playwright E2E tooling** availability check.

Supports human-readable console diagnostics with actionable remediation hints as well as machine-readable `--json` output.

## Structured Browser Python Exception Reporting

Inside `RuntimeRenderer` (`client/vdom.py`) and `mount_app` (`client/bootstrap.py`):

- Unhandled synchronous and asynchronous Python exceptions inside component mounts or event handlers emit structured `runtime_error` patch operations (`exc_type`, `message`, `context`, `event_name`).
- When `App(debug=True)`, `/_pyfront/bootstrap` forwards `debug: true`, attaching `filename`, `lineno`, `function`, and the full Python traceback rendered in `#pf-runtime-banner`.
- When `App(debug=False)` (default production posture), internal filenames, line numbers, and tracebacks are suppressed; browser users see a sanitized message.

## `pyfront profile <target> [--cold-only] [--timeout 30] [--json]`

Implemented in `pyfront/cli/profiler.py`:

- Boots the ASGI target locally and drives Chromium via Playwright across cold and warm cached loads.
- Captures shell-visible timing, Time to Interactive (TTI), `snapshotHit`, breakdown timings (`downloadModuleMs`, `pyodideBootMs`, `memfsWriteMs`, `pyimportMs`, `appMountMs`), DOM patch count, and WebAssembly heap memory (`wasm_mb`).
