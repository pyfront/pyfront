# Existing Codebase Audit & Browser-Python Runtime Comparison

**Date:** 2026-12-12\
**Status:** Phase A Complete — Ready for Phase B Experimental Prototypes

---

## 1. Audit of Existing Phase 1 PyFront Implementation (`the repository root`)

Before introducing browser-side Python execution, we audited every subsystem in the working Phase 1 vertical slice (`14/14` pytest + Chromium E2E passing, `4/4` Vitest passing, Ruff & Pyright clean):

| Existing Subsystem | Location | Pivot Verdict | Rationale |
|---|---|---|---|
| **Server ASGI & WebSockets** | `packages/python/pyfront/server/asgi.py` | **Retain & Evolve** | Starlette HTTP/WS routing, `importlib.resources` asset serving, Origin validation, CSP headers, and `anyio.to_thread.run_sync` offloading remain essential. CSP will add `'wasm-unsafe-eval'` when Pyodide/MicroPython WASM is enabled. |
| **Session Isolation & Context** | `packages/python/pyfront/server/session.py` | **Retain & Evolve** | `Session`, `InMemorySessionStore`, `SessionStore` protocol, `secrets.token_urlsafe(32)` + `hmac.compare_digest` verification, and TTL cleanup remain directly reusable. |
| **Wire Protocol v1** | `packages/python/pyfront/protocol/messages.py` | **Retain & Evolve** | Envelope versioning, `ErrorCode`, `ping`/`pong`, `patch`, and `error` schemas remain valuable; evolve into `v: 2` or extend `v: 1` with RPC invoke/return frames between browser Python and server Python. |
| **Component API & `Element` IR** | `packages/python/pyfront/components/core.py`, `core/element.py` | **Retain & Evolve** | `Page`, `Container`, `Card`, `Column`, `Row`, `Stack`, `Heading`, `Text`, `Button`, `Input`, `Show` and `Element` IR map cleanly to **browser-executed Python** rendering. |
| **Styling & Design Tokens** | `packages/python/pyfront/styling/theme.py`, `packages/frontend/src/styles/` | **Retain** | CSS Custom Properties (`tokens.css`, `base.css`, `components.css`) and `validate_inline_style` are runtime-agnostic and immediately reusable. |
| **Client Expr AST & Actions** | `packages/python/pyfront/reactive/signals.py` | **Replace / Supersede (Preserve until Phase D)** | Currently emits a JSON `Expr` AST evaluated in JS because Python didn't run in the browser. Under browser-side Python execution, real Python lambdas/functions (`pf.state`, `@pf.client`) execute directly in Python! |
| **TypeScript + SolidJS Renderer** | `packages/frontend/src/` (`29.10 kB` raw / `9.82 kB` gzip JS) | **Preserve as Legacy Baseline** | Kept intact during Phases B–D for side-by-side benchmarking and rollback safety; never deleted until browser-Python replacement passes full E2E acceptance tests. |
| **CLI, Packaging, Tests** | `cli/`, `pyproject.toml`, `tests/` | **Retain & Expand** | `uv` venv, Hatchling wheel config, Ruff, Pyright, pytest, and Playwright Chromium E2E harness provide the exact verification foundation needed for Phase B–E. |

---

## 2. Browser-Python Runtime Comparison Matrix (Phase A Facts)

| Dimension | **Pyodide (`314.0.8`)** | **MicroPython WASM (`1.29.0-6`)** | **Transcrypt (`3.9.5`)** | **PyScript (`@pyscript/core 0.7.31`)** | **Brython (`3.15.1`)** | **WASI (`wasm32-wasip1`)** |
|---|---|---|---|---|---|---|
| **Execution Model** | Full CPython compiled to WebAssembly | Lean Python 3 VM compiled to WebAssembly | AOT transpiler: compiles Python to JS | Orchestration kernel (`PolyScript` + `Coincident`) over Pyodide/MicroPython | In-browser Python-to-JS translator | Server/edge sandboxed Wasm |
| **Actually Runs Python in Browser?** | **Yes (CPython 3.14)** | **Yes (MicroPython subset)** | **No (runs compiled JS)** | Delegates to Pyodide or MicroPython | No (transpiles to JS at load) | No (non-browser host target) |
| **License** | `MPL-2.0` | `MIT` | `Apache-2.0` | `Apache-2.0` | `BSD-3-Clause` | `PSF-2.0` |
| **Package Footprint** | `13.23 MB` unpacked npm (~7.5–8 MB compressed core) | `2.27 MB` unpacked multi-variant (~300–400 KB single `.wasm` + `.mjs`) | Small generated JS + runtime shim | Adds PolyScript + Coincident glue atop runtime | ~1–2 MB JS stdlib bundle | N/A for browser UI |
| **Python Language & Stdlib** | Full CPython 3.14 (`dataclasses`, `typing`, `asyncio`, closures) | Python 3 subset (missing/partial stdlib; no CPython C-API) | Python 3.9 syntax ceiling; low-maintenance | Inherits chosen worker/main runtime | Broad syntax, subtle runtime diffs | Full CPython subset |
| **3rd-Party Packages** | Pure-Python wheels + Wasm scientific stack (NumPy, Pandas) | Pure-Python subset only (no C/Pyodide wheels) | Very limited | Inherits Pyodide/MicroPython | Pure Python subset | WASI builds |
| **Browser DOM / WebGL Interop** | `from js import ...` + `PyProxy` (requires disposal hygiene) | `import js` FFI | Direct JS object calls | `pyscript.web` + JS FFI | `browser.document` | None (requires host bindings) |

---

## 3. Main Thread vs. Web Worker + `SharedArrayBuffer` Trade-offs

| Architecture | DOM Latency | UI Responsiveness | Deployment Requirements | Complexity |
|---|---|---|---|---|
| **Main Thread Wasm** | Direct DOM access (0 `postMessage` hops) | Heavy Python compute blocks UI paint | Standard HTTP/HTTPS (no COOP/COEP headers required) | Low |
| **Web Worker (`postMessage`)** | Async UI patch messages from Worker -> Main Thread | Main thread stays 60fps even during heavy Python compute | Standard HTTP/HTTPS (no COOP/COEP headers required) | Medium |
| **Web Worker + `SharedArrayBuffer`** | Supports synchronous-looking worker->DOM proxies (`Coincident`) | Non-blocking worker | **Requires COOP + COEP headers** on every host (breaks third-party embeds/OAuth popups unless configured) | High |

**Initial Hypothesis (To Test in Phase B):**
- **Pyodide** is the primary candidate because PyFront promises genuine Python semantics (`dataclasses`, `typing`, closures, pure-Python packages, `asyncio`).
- **MicroPython WASM** should be benchmarked as an optional lightweight mode for latency/bandwidth-sensitive apps.
- **Main-thread vs. `postMessage` Web Worker** (without forcing mandatory COOP/COEP headers) should be evaluated in Phase D after Phase B validates raw runtime performance, memory, and FFI overhead.

---

## 4. Phase B Experimental Plan (`experiments/browser-python/`)

Directory layout to create once Phase B dependencies are approved:

```text
experiments/browser-python/
├── README.md
├── shared-demo/          # Common 12-feature specification & ASGI backend server
├── pyodide/              # Prototype 1: CPython/Pyodide in Chromium
├── micropython/          # Prototype 2: MicroPython WASM in Chromium
├── transcrypt/           # Prototype 3: Transcrypt Python->JS build (isolated .venv)
├── benchmarks/           # Reproducible Playwright + Chromium CDP benchmark runner
└── results/              # Raw JSON + Markdown benchmark report
```

### Identical 12-Feature Test Application
Every prototype must implement:
1. Component tree (`Column`, `Heading`, `Text`, `Button`, `Input`, `Show`).
2. Interactive counter (`+1`, `-1`, `Reset`).
3. Browser-side state (`pf.state(0)`).
4. Derived values (`lambda: f"Double: {count.value * 2}"`).
5. Conditional rendering (`Show` when `count.value >= 3`).
6. Input binding (live text preview).
7. Button click events executed locally in frontend logic.
8. Form validation (non-empty name + min length check).
9. Browser-local interaction (`localStorage` / DOM title or counter) with **0 backend requests**.
10. Explicit backend Python function (`@server` endpoint).
11. Frontend <-> Backend Python round trip (`fetch` / WS).
12. Light/dark theme toggle.

### Phase B Execution Status (Completed 2026-12-12)
All five experimental targets (`pyodide-main`, `pyodide-worker`, `micropython-main`, `micropython-worker`, `transcrypt`) were built, functionally verified across all 12 features with zero console/page errors, and benchmarked in Chromium `160.0.8195.19`. See [benchmarking-results.md](benchmarking-results.md) and [ADR-0007](../decisions/ADR-0007-browser-python-runtime.md) for the full measured dataset and final selection of **Pyodide `314.0.8` in Web Worker mode**.
