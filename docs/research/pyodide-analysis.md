# Pyodide Runtime Analysis

**Date:** 2026-12-12\
**Status:** Phase A Research (Verified registry & official docs; Phase B prototype measurements pending)

---

## 1. Verified Registry & Package Facts

- **npm package:** `pyodide`
- **Latest version observed (2026-12-12):** `314.0.8` (`next`: `315.0.0-alpha.3`, `stable-0.29`: `0.29.5`, `stable-0.27`: `0.27.8`)
- **License:** `MPL-2.0`
- **Unpacked npm package size (`pyodide@314.0.8`):** `13,876,577` bytes (`13.23 MB`, `14` files)
- **Core compressed transfer footprint (reported in docs):** ~7.5–8 MB compressed (~20–25 MB uncompressed in memory for core Wasm + stdlib; scientific packages such as NumPy/Pandas add ~8–16+ MB compressed per package).

---

## 2. Runtime & Language Capabilities

### CPython Compatibility & Version
- Pyodide compiles upstream CPython to WebAssembly via Emscripten.
- `pyodide@314.0.8` aligns with **Python 3.14**, matching CPython semantics (dataclasses, typing, exceptions, `asyncio`, closures, decorators, comprehensions, generators, `re`, `json`, etc.).
- Recent Emscripten/CPython Wasm builds leverage WebAssembly stack switching (JSPI / Asyncify paths) so Python coroutines integrate with JS `Promise`s.

### Package Installation & Native Extensions
- **Pure-Python wheels (`py3-none-any.whl`):** Installable at runtime via `micropip` or pre-packaged into self-hosted static directories.
- **Native C/C++/Rust/Fortran extensions:** Cannot run arbitrary host `.pyd`/`.so` wheels; they must be compiled to `wasm32-emscripten` (Pyodide provides prebuilt Wasm wheels for major packages like NumPy, Pandas, SciPy, etc.).
- **Offline / Self-Hosted Production Deployment:** All Pyodide core `.wasm`, `.js`, `python_stdlib.zip`, and `pyodide-lock.json` files can be hosted locally from PyFront's ASGI server (`/_pyfront/pyodide/...`) with strong HTTP caching (`Cache-Control: public, immutable`) — zero external CDN dependency required.

---

## 3. Browser Execution, DOM Interop & Concurrency

### JS / Python Interoperability
- Bidirectional FFI via `from js import document, window, fetch` and `pyodide.ffi.create_proxy` / `to_js`.
- **Critical Memory Risk (`PyProxy` leaks):** Passing Python callables directly to `addEventListener` creates `PyProxy` objects that are **not** automatically garbage-collected if referenced indefinitely by JS; PyFront's internal bridge must either use central delegated JS listeners or track and `.destroy()` proxies on component unmount.

### Main Thread vs. Web Worker
- **Main Thread:** Direct synchronous DOM access (`document.createElement`, `textContent`, `addEventListener`) with zero `postMessage` serialization cost. Risk: long-running Python compute or initial Wasm instantiation briefly blocks UI painting.
- **Web Worker:** Non-blocking heavy computation and `OffscreenCanvas` rendering; communicates with main thread via `postMessage` (structured clone / `ArrayBuffer` transfers) or `SharedArrayBuffer` + `Atomics` (which requires `Cross-Origin-Opener-Policy: same-origin` and `Cross-Origin-Embedder-Policy: require-corp` HTTP headers).
- **Browser Threading Limits:** Python `threading.Thread` does not give true parallel preemptive OS threads in standard browser contexts without COOP/COEP + `SharedArrayBuffer` pthreads; `asyncio` + cooperative `await` (or dedicated Web Workers) is the portable browser concurrency model.

### Memory & Heap Caps
- Pyodide supports `maxMemoryBytes` in `loadPyodide()` to prevent unbounded Wasm linear memory growth.
- Peak vs. idle memory on Windows/Linux Chromium must be measured directly in Phase B.

---

## 4. Security & Deployment Implications

- **Content Security Policy (CSP):** Standard WebAssembly compilation in browsers requires `'wasm-unsafe-eval'` in `script-src` (note: `'wasm-unsafe-eval'` is safer than `'unsafe-eval'` because it does not permit arbitrary JS `eval()`).
- **Client Trust Boundary:** Everything running inside Pyodide lives in the user's browser and must be treated as **untrusted** by the Python ASGI backend. Secrets, database credentials, and authorization enforcement must remain strictly in server-executed Python.

---

## 5. Phase B Experimental Verification & Findings (2026-12-12)

Measured in headless Chromium `160.0.8195.19` against `pyodide@314.0.8` (CPython `3.14.2`):
- **Actual HTTP Gzipped Wire Download:** `6,186.47 kB` (`6.041 MB`: `3.53 MB` `.wasm`, `2.50 MB` `python_stdlib.zip`, `268 kB` JS, `27.6 kB` lock JSON). Cached warm reload: **`1.26 kB`**.
- **Startup Times:** Cold `5,199.82 ms` (main) / `5,415.65 ms` (worker); Warm `3,899.19 ms` (main) / `3,921.64 ms` (worker) — confirming warm boot is Wasm/stdlib initialization bound (~3.9s), not network bound.
- **Compatibility Probes:** **15 / 15 passed** (`dataclasses`, `typing`, `json`, `re`, `asyncio`, `collections`, `itertools`, `functools`, `datetime`, `decimal`, `urllib.parse`, `@dataclass`, `match/case`, closures, full exception tracebacks).
- **Main Thread vs. Web Worker:**
  - Click latency: `0.2 ms` (main) vs `0.3 ms` (worker).
  - 250k-loop compute UI freeze (`max_raf_delta_ms`): **`66.6 ms` freeze on main thread** vs **`16.8 ms` locked 60fps in Web Worker**.
  - Memory (JS Heap + Wasm Linear): `9.94 + 30.0 = 39.94 MB` init / `42.30 MB` peak (main) vs `1.80 + 30.0 = 31.80 MB` init / `33.01 MB` peak (worker).

**Conclusion:** Validated as PyFront's primary browser Python runtime in Web Worker mode ([ADR-0007](../decisions/ADR-0007-browser-python-runtime.md), [ADR-0009](../decisions/ADR-0009-browser-interop.md)).
