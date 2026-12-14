# Browser-Python Performance Strategy (Updated Phase G1)

**Status:** Implemented & Measured ([ADR-0010](../decisions/ADR-0010-dependency-management-and-snapshots.md))

---

## 1. Bottlenecks Profiled (Phase B -> Phase G1)
From Chromium sub-stage instrumentation and [benchmarking-results.md](../research/benchmarking-results.md):
1. **Cold Network Download (`~6.24 MB` gzip):** `pyodide.asm.wasm` (`3.53 MB`), `python_stdlib.zip` (`2.55 MB`), and `pyodide.asm.mjs` (`261 kB`).
2. **Warm CPU Initialization (`~3.76 s` -> `510 ms`):** Before Phase G1, repeat reloads spent `~2.9–3.8 s` re-running `_Py_Initialize`, stdlib setup, and `260 ms` in `pyimport` despite hitting HTTP cache.
3. **Cold `bundle.json` & Eager Imports:** Eliminated duplicate bundle strings via `?split=1` (`54 kB -> 27.6 kB`) and added PEP 562 lazy submodule exports (`pyimportMs`: `~260 ms -> ~110 ms` cold / `1.3 ms` warm).
4. **IndexedDB Memory Snapshot Cache:** Pre-boot CPython + `pyfront.bootstrap` snapshot stored in `pyfront-runtime-v1` IndexedDB reduces warm TTI from `4,112.52 ms` to **`846.02 ms`**.
5. **Bridge & Compute:** Worker `postMessage` + `requestAnimationFrame` coalescing yields `16.7 ms` local click median (`0` backend requests, `0` UI freezes).

---

## 2. Concrete Optimization Levers

| Target | Technique | Expected Effect |
|---|---|---|
| **Perceived Load Time (LCP)** | Immediate HTML/CSS app shell + optional SSR/pre-rendered static snapshot (later phase) while Pyodide boots in Worker | Users see styled UI chrome in `< 100 ms` instead of blank white screen during 3.9–5.4s boot. |
| **Repeat Visits** | Serve Pyodide assets with `Cache-Control: public, max-age=31536000, immutable` + `GZip`/`Brotli` compression; evaluate Service Worker / IndexedDB `WebAssembly.Module` caching | Eliminates `6.04 MB` repeat download (`0.51 kB` observed warm reload). |
| **DOM Mutation Cost** | Coalesce multiple Python `State` updates per event tick into a single batched patch array applied once per `requestAnimationFrame` | Avoids multiple Worker <-> Main `postMessage` round trips and layout thrashing. |
| **Event Listeners** | Central event delegation on `#pf-root` in JS | Zero per-element `PyProxy` allocations; constant listener memory. |
| **Large Lists / Tables** | Windowed/virtualized list rendering (`pf.VirtualList` / `pf.Table` in Phase 3) so only visible rows mount DOM nodes | Keeps DOM size and Worker patch payloads `O(viewport)` instead of `O(N)`. |
| **Memory Bounds** | `maxMemoryBytes` configuration on `loadPyodide()`, automatic `Scope.dispose()` on unmount, lazy `import()` for Three.js/charts | Prevents runaway Wasm heap growth and keeps base JS bridge `< 5 kB` gzip. |

Every optimization introduced in Phases D+ will be measured with [run_benchmarks.py](../../experiments/browser-python/benchmarks/run_benchmarks.py) before claiming gains.
