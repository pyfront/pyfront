# MicroPython WebAssembly Runtime Analysis

**Date:** 2026-12-12\
**Status:** Phase A Research (Verified registry & official docs; Phase B prototype measurements pending)

---

## 1. Verified Registry & Package Facts

- **npm package:** `@micropython/micropython-webassembly-pyscript`
- **Latest version observed (2026-12-12):** `1.29.0-6`
- **License:** `MIT`
- **Unpacked npm package size:** `2,378,759` bytes (`2.27 MB`, `7` files — bundles multiple variants including standard and `settrace` debug builds).
- **Single-runtime footprint (official docs):** `micropython.wasm` + `micropython.mjs` is ~300–400 KB uncompressed (~150–200 KB compressed), booting in ~50–100 ms in modern browsers.

---

## 2. Compatibility & Technical Trade-offs

### Language & Standard Library Differences (Not Full CPython)
MicroPython is a compact, from-scratch Python 3 implementation originally built for microcontrollers:
- **Supported:** Core Python 3 syntax, functions, classes, closures, exceptions, basic generators, `json`, `re` (subset), `uasyncio` / `asyncio` subset, `sys`, `gc`.
- **Missing / Divergent:**
  - Not full CPython: missing or partial standard library modules (`dataclasses` may be absent or minimal, `typing` annotations work only if stripped/ignored or stubbed, `inspect`, `functools`, `itertools`, `urllib`, `datetime` differ or are absent).
  - **Incompatible package format:** Cannot install PyPI/Pyodide wheels with C extensions unless statically compiled into the custom `.wasm` binary.
  - Pure-Python third-party packages frequently depend on CPython stdlib features missing in MicroPython.

### Browser Interop & Execution
- Exposes a bidirectional JS FFI (`import js`) allowing direct DOM manipulation, event callbacks, `fetch`, `localStorage`, and timers.
- Supports `loadMicroPython()` in both the main thread and Web Workers.

---

## 3. Phase B Experimental Verification & Role Assessment (2026-12-12)

Measured in headless Chromium `160.0.8195.19` against `@micropython/micropython-webassembly-pyscript@1.29.0-6`:
- **Actual HTTP Gzipped Wire Download:** `226.79 kB` (main) / `227.39 kB` (worker) — ~27x smaller than Pyodide (`197.6 kB` `.wasm` + `30.9 kB` `.mjs`). Warm reload: `0.51–1.26 kB`.
- **Startup Times:** Cold `177.36 ms` (main) / `225.95 ms` (worker); Warm `68.27 ms` (main) / `100.51 ms` (worker).
- **Compatibility Probes (Verified):** **7 / 15 passed** (`json`, `re`, `asyncio`, `collections`, `itertools`, `functools`, `datetime`, closures). **Failed 8 / 15**: missing `dataclasses`, `typing`, `decimal`, `urllib.parse`, `match/case` syntax, and standard exception message parity (`"divide by zero"` vs `"division by zero"`). Also required explicit `asyncio.create_task()` and `time.ticks_ms()` adjustments.
- **Compute & Memory:** 250k loop took `~200–207 ms` (~2.5x slower than Pyodide), freezing main-thread rAF at `200.0 ms` vs `16.7 ms` in Worker; Wasm linear memory grew from `16.19 MB` to `32.25 MB`.

| Potential Role | Verdict | Rationale |
|---|---|---|
| **Primary Runtime** | **Rejected** | 7/15 compatibility score fails modern Python expectations (`dataclasses`, `typing`, `match/case`, pure-Python PyPI packages). |
| **Optional `mode="lite"`** | **Deferred Option** | Viable for future bandwidth-critical micro-apps where `227 kB` / `~100 ms` boot outweighs subset limits. |
