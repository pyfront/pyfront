# ADR-0007: Primary Browser Python Runtime Selection (Pyodide 314.0.8 + Worker Isolation)

**Status:** Accepted (Phase C — Evidence-Based)\
**Date:** 2026-12-12\
**Supersedes / Evolves:** Phase 1 client AST model ([ADR-0001](ADR-0001-frontend-runtime.md), [ADR-0003](ADR-0003-state-model.md)) upon Phase D implementation.

## Context
PyFront's architectural pivot requires **frontend application logic to execute in real Python in the browser** without requiring developers to write JavaScript, React, or SolidJS, and without server round trips for ordinary local UI interactions.

In Phase B, we built identical 12-feature prototypes and benchmarked five configurations in headless Chromium `160.0.8195.19` ([benchmarking-results.md](../research/benchmarking-results.md)).

## Measured Evidence Summary

| Criterion | Pyodide `314.0.8` (Worker) | MicroPython `1.29.0-6` (Worker) | Transcrypt `3.9.5` |
|---|---|---|---|
| **True Browser Python Execution** | Yes (CPython `3.14.2`) | Yes (MicroPython subset) | No (AOT JS transpiler) |
| **Python Compatibility Probes** | **15 / 15** | 7 / 15 | 3 / 15 (JS semantics leaks) |
| **Cold Wire Download (gzip)** | `6,186.47 kB` (`6.04 MB`) | `227.39 kB` | `15.91 kB` |
| **Cold / Warm Boot** | `5,415.65 ms` / `3,921.64 ms` | `225.95 ms` / `100.51 ms` | `116.20 ms` / `64.03 ms` |
| **Click Latency (median)** | `0.3 ms` | `0.3 ms` | `0.0 ms` |
| **250k-Loop Compute & UI Freeze** | `80.4 ms` / `16.8 ms` max rAF (0 freeze) | `199.6 ms` / `16.7 ms` max rAF (0 freeze) | `6.1 ms` / `16.8 ms` |
| **Peak Mem (JS + Wasm)** | `3.01 + 30.0 = 33.01 MB` | `3.31 + 32.25 = 35.56 MB` | `3.36 MB` |

## Decision
1. **Select Pyodide `314.0.8` (CPython `3.14` Wasm) as PyFront's primary browser Python runtime.**
   - Pyodide is the only runtime tested that passes **15/15** modern Python compatibility checks (`dataclasses`, `typing`, `asyncio`, `match/case`, `decimal`, `urllib.parse`, standard exception tracebacks, pure-Python PyPI wheels, and scientific Wasm packages).
   - Executing real user code on MicroPython (7/15) or Transcrypt (Python 3.9 JS transpiler with leaky JS semantics) would violate PyFront's core promise (*"Write Python. Run Python."*).
2. **Reject Transcrypt as a PyFront runtime.**
   - It does not execute Python, breaks on Python 3.10–3.14 syntax, and leaks JS constructor/object quirks (`Headers()` without `new`, `dict` vs JS object, identifier mangling).
3. **Keep MicroPython WASM (`1.29.0-6`) as a documented optional future lightweight mode (`mode="lite"`), NOT the default.**
   - Its `227 kB` footprint and `68–100 ms` warm boot are compelling for constrained micro-apps or instant-boot shells, provided users explicitly opt into its Python subset constraints.
4. **Preserve the Phase 1 SolidJS renderer untouched until Phase D/E E2E acceptance passes.**

## Honest Drawbacks & Mitigations
- **Drawback 1 (`6.04 MB` cold download, `~3.9 s` warm boot):** Self-host Pyodide assets from PyFront's ASGI server with `Cache-Control: public, max-age=31536000, immutable`, gzip/Brotli compression, immediate HTML splash/skeleton rendering, and future SSR/static shell preview so the user sees UI chrome at `<100 ms` while Pyodide boots in the Worker.
- **Drawback 2 (`~33 MB` Wasm + JS memory):** Configure `maxMemoryBytes` guards where appropriate and keep heavy optional packages (`numpy`, `three.js`) lazy-loaded on demand.
- **Drawback 3 (CSP):** Serve CSP `script-src 'self' 'wasm-unsafe-eval'` (allowing WebAssembly compilation without enabling JS `'unsafe-eval'`).

## Re-evaluation Trigger
Re-evaluate if future Pyodide releases introduce snapshot/pre-initialized memory images (`_loadSnapshot`) that reduce warm boot below `500 ms`, or if an application profile demonstrates high demand for `mode="lite"` (MicroPython).
