# ADR-0009: Internal Browser Interoperability Layer & Web Worker Architecture

**Status:** Accepted (Phase C)\
**Date:** 2026-12-12

## Context
Phase B measured both **Main-Thread** and **Web Worker** execution in Chromium for Pyodide `314.0.8` and MicroPython `1.29.0-6`:
- **Main-Thread Pyodide:** `66.6 ms` `max_raf_delta_ms` during a `81.5 ms` Python compute loop (~4 dropped frames); `9.94 MB` main-thread JS heap; direct `PyProxy` DOM access risks memory leaks if proxies are not explicitly `.destroy()`-ed.
- **Web Worker Pyodide (`postMessage`):** **`16.8 ms` `max_raf_delta_ms`** (0 dropped frames, smooth 60fps); **`1.80 MB` main-thread JS heap**; `+0.1 ms` click latency (`0.3 ms` vs `0.2 ms` median); **zero COOP/COEP HTTP header requirement** (unlike `SharedArrayBuffer` / `Coincident` in PyScript).

Meanwhile, Phase B also evaluated reusing `@pyscript/core` (`0.7.31`): PyScript optimizes `<script type="py">` tag lifecycles and `Coincident` (`SharedArrayBuffer`), whereas our thin custom Worker + DOM patch applier (`worker.js` + main-thread patcher) weighed `< 2 kB` gzipped and matched PyFront's reactive tree + ASGI session model directly.

## Decision
1. **Run Browser Python (Pyodide) Inside a Dedicated Web Worker (`postMessage`) by Default:**
   - The Worker owns 100% of the Python component tree, reactive `State` graph, event handlers, validation, and WebSocket/fetch RPC client.
   - The browser main thread runs a **minimal internal JS interoperability & DOM renderer (`< 5 kB` gzipped)** that:
     - Renders an immediate loading shell before Pyodide boots.
     - Applies batched JSON DOM mutation patches (`mount`, `set_text`, `set_prop`, `set_attr`, `insert_child`, `remove_child`, `set_theme`) inside `requestAnimationFrame` / microtask batches.
     - Uses central **event delegation** on `#pf-root` (eliminating per-element `PyProxy` allocations and memory leaks completely!).
     - Executes browser API requests sent from Python wrappers (`pf.browser.storage`, `pf.browser.clipboard`, `pf.browser.location`, `pf.browser.focus`, `pf.browser.timers`, `pf.browser.history`) and returns results asynchronously.
     - Dynamically imports optional GPU/graphics adapters (`three` / 2D Canvas / charts) strictly on the main thread when a `View3D` or `Canvas` node mounts.

2. **Do Not Couple PyFront to `@pyscript/core`:**
   - PyFront keeps direct ownership over its thin Pyodide loader and DOM patcher without external `PolyScript`/`Coincident` dependencies and without forcing COOP/COEP headers on deployments.

3. **Keep JavaScript strictly internal:**
   - Normal PyFront developers interact only with Python APIs (`pf.browser.*`, `pf.State`, components, `@pf.server`). Advanced users still have an optional JS/TS custom widget escape hatch.

## Consequences
- UI rendering stays smooth at 60fps even while Pyodide boots or runs moderate Python computations.
- Zero `PyProxy` DOM event listener leaks because JS owns DOM listeners and sends pure JSON event envelopes (`{ handler_id, value, ... }`) into the Worker.
- Synchronous blocking calls to `document.getElementById(...).offsetWidth` from Python are asynchronous (`await pf.browser.measure(node)`) — explicit, predictable, and non-blocking.
