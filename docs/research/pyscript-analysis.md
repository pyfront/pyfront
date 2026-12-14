# PyScript & Companion Browser-Python Architecture Analysis

**Date:** 2026-12-12\
**Status:** Phase A Research (Verified registry & official architecture docs)

---

## 1. Verified Registry & Package Facts

- **npm package:** `@pyscript/core`
- **Latest version observed (2026-12-12):** `0.7.31` (`next`: `0.5.3-rc1`)
- **License:** `Apache-2.0`

---

## 2. Architecture Stack

PyScript is a modular browser Python platform composed of four layers:
1. **WASM Runtimes:** Pyodide (CPython) and MicroPython.
2. **PolyScript Kernel:** Low-level loader bootstrapping `<script type="py">` / `<script type="mpy">` tags, event attributes, and worker hooks.
3. **Coincident:** Cross-thread proxy/coordination library handling worker RPC and `SharedArrayBuffer` sync calls when COOP/COEP headers are present.
4. **PyScript Layer (`pyscript.*`):** High-level wrappers (`pyscript.web` DOM helpers, `PyWorker`, `pyscript.fetch`, `storage`, `py_import`).

---

## 3. Integration vs. Dedicated PyFront Layer Evaluation

| Aspect | Adopting `@pyscript/core` Directly | PyFront Dedicated Thin Bootstrapper over Pyodide/MicroPython |
|---|---|---|
| **Runtime initialization** | Tag-driven (`<script type="py">`, `py-config` TOML/JSON) | Programmatic ASGI-integrated bootstrap aligned with PyFront `Session` + `session_token` + WebSocket transport |
| **Worker / SAB coupling** | `Coincident` encourages `SharedArrayBuffer` for synchronous proxy APIs, requiring COOP/COEP headers on every deployment | PyFront can default to standard `postMessage` / main-thread async without forcing COOP/COEP on users unless explicitly opted into |
| **Component & reactive model** | Imperative DOM (`pyscript.web` / `document`) — no built-in component tree, signal reactivity, or Python server RPC protocol | PyFront owns its reactive state (`pf.signal` / `pf.state`), component reconciliation, theme tokens, and `@pf.server` WebSocket RPC |
| **Bundle control** | Ships PyScript/PolyScript conventions & config loader | Minimal JS glue focused solely on Pyodide/MicroPython boot, DOM patching, event delegation, and WebSocket transport |

**Phase B Experimental Decision (2026-12-12):** Verified directly via our Pyodide & MicroPython Web Worker prototypes ([worker.js](../../experiments/browser-python/pyodide/worker.js), [worker.html](../../experiments/browser-python/pyodide/worker.html)): a dedicated Worker + JSON DOM-patch loader required `< 2 kB` gzipped of JS (`596 B` `worker.js` + `~770 B` HTML script), added only `+0.1 ms` click latency (`0.3 ms` median), kept UI animations locked at `16.8 ms` (60fps), and required **zero COOP/COEP headers**. Therefore, PyFront will **not** adopt `@pyscript/core` as a dependency ([ADR-0009](../decisions/ADR-0009-browser-interop.md)), avoiding external PolyScript/Coincident coupling while retaining full control over PyFront's component model and ASGI protocol.

---

## 4. Other Browser Python Technologies Surveyed

| Technology | Latest Observed | Mechanism | Fit for PyFront |
|---|---|---|---|
| **Brython** | PyPI `3.15.1` | Translates Python 3 to JS in-browser via JS parser | No Wasm download, but slower compute, non-CPython runtime semantics, and no C-extension stack. |
| **PyPy / WASM** | Experimental | JIT-based Python | Impractical in browsers due to Wasm lack of dynamic JIT code emission. |
| **WASI (`wasm32-wasip1`)** | CPython Tier 2/3 PEP 11 | Server/edge sandbox Wasm target | Great for cloud/edge sandboxing, not browser DOM/WebGL/event-loop UI execution. |
