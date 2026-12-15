# Debugging & Profiling PyFront Applications

## 1. Read-Only Environment & Provisioning Diagnostics

Run `pyfront doctor` to inspect your project without downloading files, modifying lockfiles, or installing packages:

```bash
pyfront doctor --target app:app
pyfront doctor --json
```

`doctor` checks:

- Python compatibility (`>=3.11`) and bridge assets.
- `[server].dependencies` against installed distribution metadata (`ERROR` if missing/incompatible, `uv sync` hint).
- Pyodide `314.0.8` manifest integrity and full SHA-256 digests.
- Optional Three.js `0.187.0` readiness (checked as required when `[runtime].three = true` or detected in client AST; marked `OK` when not required).
- `pyfront.lock.json` structural validity and freshness/drift against `pyfront.toml`.
- Cached browser wheel SHA-256 integrity and AST client/server boundaries.
- Optional Playwright E2E tooling (`WARN` if absent; does not fail readiness).

### Common Recovery Commands

- Runtime hash or manifest error: `pyfront setup --force`
- Missing/corrupted browser wheels: `pyfront setup` (or `pyfront deps fetch`)
- Lockfile drift after editing `pyfront.toml`: `pyfront deps lock`
- Missing host server dependency: `uv sync`

## 2. Browser Python Tracebacks

Enable development tracebacks on your `App`:

```python
app = pf.App(title="My App", debug=True)
```

Unhandled exceptions inside mounts or event handlers render `#pf-runtime-banner` with the Python exception type, module location, handler context, and full traceback. Keep `debug=False` in production so internal file paths and stack traces stay hidden from end users.

## 3. Startup & Memory Profiling

```bash
pyfront profile app:app
pyfront profile app:app --json
```

Measures shell-visible time, cold and warm Time to Interactive (TTI), Pyodide boot/import/mount phase timings, IndexedDB snapshot hit status, DOM patch count, and WebAssembly heap memory.
