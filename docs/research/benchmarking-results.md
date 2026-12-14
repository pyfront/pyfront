# Browser-Python Runtime Benchmarking Results (Phase B)

**Date:** 2026-12-12\
**Raw Data:** [benchmark_results.json](../../experiments/browser-python/results/benchmark_results.json)\
**Runner:** [run_benchmarks.py](../../experiments/browser-python/benchmarks/run_benchmarks.py)

---

## 1. Test Environment

| Parameter | Measured Value |
|---|---|
| **OS** | `Windows-11-10.0.26300-SP0` (`AMD64`) |
| **CPU** | `AMD64 Family 25 Model 80 Stepping 0, AuthenticAMD` (16 logical CPUs) |
| **Browser** | Chromium `160.0.8195.19` (Playwright headless) |
| **Host Server** | Starlette + Uvicorn + `GZipMiddleware(minimum_size=256)` on Python `3.14.9` |
| **Runtime Versions** | Pyodide `314.0.8` (CPython `3.14.2`), MicroPython WASM `1.29.0-6` (`3.4.0` compat), Transcrypt `3.9.5` |

---

## 2. Actual Browser-Delivered Wire Sizes (Gzipped HTTP Transfer)

Measured via ASGI `WireByteTrackerMiddleware` capturing exact `GZipMiddleware` bytes delivered to Chromium across **both** the main page and Web Workers:

| Prototype | Cold Total Wire | WASM (gzip) | Stdlib Zip | JS Glue / Runtime | App Code (`.py`/`.js`) | HTML + CSS | Warm Cached Reload Wire |
|---|---|---|---|---|---|---|---|
| **Pyodide `314.0.8` (Main)** | **6,186.12 kB** (`6,334,585 B`) | `3,531,425 B` | `2,503,760 B` | `267,932 B` (+`27,567 B` lock JSON) | `2,762 B` | `1,139 B` | **0.51 kB** (`519 B`) |
| **Pyodide `314.0.8` (Worker)** | **6,186.47 kB** (`6,334,948 B`) | `3,531,425 B` | `2,503,760 B` | `268,528 B` (+`27,567 B` lock JSON) | `1,757 B` | `1,911 B` | **1.26 kB** (`1,291 B`) |
| **MicroPython `1.29.0-6` (Main)** | **226.79 kB** (`232,238 B`) | `197,646 B` | `0 B` (built-in) | `30,912 B` | `2,541 B` | `1,139 B` | **0.51 kB** (`519 B`) |
| **MicroPython `1.29.0-6` (Worker)** | **227.39 kB** (`232,848 B`) | `197,646 B` | `0 B` (built-in) | `31,510 B` | `1,779 B` | `1,913 B` | **1.26 kB** (`1,293 B`) |
| **Transcrypt `3.9.5` (Compiled JS)** | **15.91 kB** (`16,289 B`) | `0 B` | `0 B` | `12,414 B` | `2,996 B` | `879 B` | **0.25 kB** (`259 B`) |

---

## 3. Startup, Interaction Latency, Responsiveness & Memory

| Prototype | Cold Ready | Warm Ready | Click Median (p95) | Validation Median (p95) | Backend `/api/greet` RT | 250k-Loop Compute | Max rAF Frame Delta (UI Freeze) | Init Mem (JS + Wasm) | Peak Mem (JS + Wasm) |
|---|---|---|---|---|---|---|---|---|---|
| **Pyodide Main** | `5,199.82 ms` | `3,899.19 ms` | `0.2 ms` (`0.3 ms`) | `0.05 ms` (`0.1 ms`) | `64.31 ms` | `81.5 ms` | **`66.6 ms`** *(frozen)* | `9.94 + 30.0 = 39.94 MB` | `12.30 + 30.0 = 42.30 MB` |
| **Pyodide Worker** | `5,415.65 ms` | `3,921.64 ms` | `0.3 ms` (`0.6 ms`) | `0.35 ms` (`0.5 ms`) | `64.70 ms` | `80.4 ms` | **`16.8 ms`** *(60fps)* | `1.80 + 30.0 = 31.80 MB` | `3.01 + 30.0 = 33.01 MB` |
| **MicroPython Main** | `177.36 ms` | `68.27 ms` | `0.2 ms` (`0.4 ms`) | `0.10 ms` (`0.3 ms`) | `65.04 ms` | `207.3 ms` | **`200.0 ms`** *(frozen)* | `2.28 + 16.19 = 18.47 MB` | `2.75 + 32.25 = 35.00 MB` |
| **MicroPython Worker** | `225.95 ms` | `100.51 ms` | `0.3 ms` (`0.9 ms`) | `0.30 ms` (`0.6 ms`) | `64.81 ms` | `199.6 ms` | **`16.7 ms`** *(60fps)* | `1.80 + 16.19 = 17.99 MB` | `3.31 + 32.25 = 35.56 MB` |
| **Transcrypt (JS)** | `116.20 ms` | `64.03 ms` | `0.0 ms` (`0.1 ms`) | `0.00 ms` (`0.1 ms`) | `64.23 ms` | `6.1 ms` | `16.8 ms` | `2.01 + 0 = 2.01 MB` | `3.36 + 0 = 3.36 MB` |

### Key Analytical Findings
1. **Worker `postMessage` bridge overhead is negligible (`+0.1 ms` to `+0.3 ms`):** Moving Python execution into a dedicated Web Worker eliminates main-thread UI frame freezes completely (`16.7–16.8 ms` steady 60fps vs `66.6–200.0 ms` main-thread freezes) and shrinks main-thread JS heap (`1.80 MB` vs `9.94 MB` in Pyodide).
2. **Pyodide warm startup is Wasm/CPython initialization bound (`~3.9 s`), not network bound:** Even when 99.98% of bytes hit Chromium's HTTP cache (`0.51 kB` over the wire), CPython Wasm instantiation + stdlib zip mounting still takes ~3.7–3.9 seconds on a fast desktop CPU.
3. **MicroPython boots ~57x faster warm (`68–100 ms`) and transfers ~27x fewer wire bytes (`227 kB`)**, but runs Python compute 2.5x slower (`~200 ms` vs `~80 ms`) and grows its Wasm linear memory from `16.19 MB` to `32.25 MB` during compute.

---

## 4. Verified Python Compatibility Probe Matrix

| Feature / Stdlib Probe | Pyodide (`314.0.8` / CPython `3.14.2`) | MicroPython (`1.29.0-6`) | Transcrypt (`3.9.5` -> JS) |
|---|---|---|---|
| `dataclasses` + `@dataclass` | **Pass** | Fail (missing) | Fail |
| `typing` | **Pass** | Fail (missing) | Fail |
| `json` | **Pass** | **Pass** | Fail (requires `window.JSON`) |
| `re` | **Pass** | **Pass** | **Pass** |
| `asyncio` | **Pass** | **Pass** | Fail |
| `collections` / `itertools` / `functools` | **Pass** | **Pass** | Partial (`itertools` only) |
| `datetime` | **Pass** | **Pass** | Fail |
| `decimal` / `urllib.parse` | **Pass** | Fail (missing) | Fail |
| `match` / `case` (Python 3.10+) | **Pass** | Fail (SyntaxError) | Fail (Python 3.9 ceiling) |
| Closures & Lambdas | **Pass** | **Pass** | **Pass** |
| Standard CPython Exception Strings | **Pass** | Partial (`"divide by zero"` diff) | Fail |
| **Total Probes Passed** | **15 / 15** | **7 / 15** | **3 / 15** *(compiled JS)* |

---

## 5. Honest Drawbacks Observed
- **Pyodide `314.0.8`:** `6.04 MB` cold compressed download and `~3.9–5.4 s` initialization time on cold/warm load are real UX costs for public content sites; requires loading skeletons / progressive splash shell and strong HTTP caching (`immutable`).
- **MicroPython `1.29.0-6`:** Missing `dataclasses`, `typing`, `decimal`, `urllib.parse`, and modern `match/case`; cannot load PyPI pure-Python packages that expect CPython stdlib.
- **Transcrypt `3.9.5`:** Does not run Python in the browser; leaked JS semantics during prototyping (`Headers()` failing without JS `new`, `dict` wrapper incompatibility with `fetch`, automatic identifier renaming `name` -> `py_name`, `get` -> `py_get`), and is pinned to Python 3.9 syntax.

---

## 6. Integrated PyFront Runtime Measurements (`examples/hello-world-py/app.py`)

Measured via [benchmark_phase_d.py](../../experiments/browser-python/benchmarks/benchmark_phase_d.py) ([phase_d_results.json](../../experiments/browser-python/results/phase_d_results.json)):

| Milestone | Shell Paint | Cold TTI / Wire | Warm TTI / Wire | `pyimportMs` / `appMountMs` | Click (p95) | RPC RT | Memory (JS + Wasm) |
|---|---|---|---|---|---|---|---|
| **Phase D Baseline** | `45.07 ms` | `6,100.26 ms` / `6,245.71 kB` | `5,629.54 ms` / `19.99 kB` | `~250 ms` / `~125 ms` | `16.6 ms` (`17.6 ms`) | `83.24 ms` | `2.67->2.90 MB` + `30 MB` |
| **Phase E/F** | `47.76 ms` | `5,135.04 ms` / `6,237.05 kB` | `4,112.52 ms` / `38.24 kB` | `259.8 ms` / `11.3 ms` | `16.6 ms` (`18.1 ms`) | `83.57 ms` | `2.73->2.96 MB` + `30 MB` |
| **Phase G1 (Snapshots + PEP 562 + Prefetch)** | `57.75 ms` | `4,926.53 ms` / `6,240.43 kB` | **`794.37 ms`** / `41.62 kB` (`snapshotHit=true`) | **`1.6 ms`** warm (`89.7 ms` cold) / `15.8 ms` warm | `16.7 ms` (`17.7 ms`) | `83.44 ms` | `2.74->2.96 MB` + `30 MB` |

Note: Zero backend HTTP/WebSocket requests occur during local client interactions across all milestones (`0` backend requests for 50 clicks). IndexedDB snapshots add `~30 MB` local browser storage per runtime hash (`snapshot_cache=True` by default, configurable via `pyfront.toml` or `App`).
