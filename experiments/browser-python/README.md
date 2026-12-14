# Browser-Python Runtime Experiments (Phase B)

Isolated prototypes comparing three approaches to browser-side Python UI execution against PyFront's Phase 1 baseline:

1. **Pyodide `314.0.8`** (`pyodide/main-thread.html`, `pyodide/worker.html`) — Genuine CPython 3.14 compiled to WebAssembly.
2. **MicroPython WASM `@micropython/micropython-webassembly-pyscript@1.29.0-6`** (`micropython/main-thread.html`, `micropython/worker.html`) — Lightweight Python 3 subset compiled to WebAssembly.
3. **Transcrypt `3.9.5`** (`transcrypt/app.py`, `transcrypt/index.html`) — Ahead-of-time Python 3.9 to JavaScript transpiler (does **not** execute Python in the browser; generated `__target__/` output is excluded from source control).

## Reproducing Benchmarks

From the repository root:

```bash
uv run python experiments/browser-python/benchmarks/run_benchmarks.py
```

Raw output is recorded in `experiments/browser-python/results/benchmark_results.json`.

### Reproducing the Transcrypt Reference Build (Optional)

Generated `experiments/browser-python/transcrypt/__target__/` files are excluded by `.gitignore`. To regenerate them locally:

```bash
cd experiments/browser-python/transcrypt
python3.9 -m venv .venv
.venv/bin/python -m pip install transcrypt==3.9.5
.venv/bin/transcrypt -b -m -n app.py
```

*(On Windows PowerShell use `.venv\Scripts\python` and `.venv\Scripts\transcrypt -b -m -n app.py`.)*
