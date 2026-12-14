# Debugging & Profiling PyFront Applications

## 1. Environment & Dependency Diagnostics

Run `pyfront doctor`:

```bash
pyfront doctor --target app:app
pyfront doctor --json
```

`doctor` verifies Python compatibility, bridge assets, Pyodide `314.0.8` SHA-256 checksums, `pyfront.toml`, `pyfront.lock.json`, cached client wheels, and client/server AST boundaries.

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
