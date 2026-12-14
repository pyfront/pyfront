# PyFront Product Vision & Ownership Contract

**Status:** Permanent Architectural Direction & Governance Policy

PyFront is an independent, Python-native frontend and full-stack application framework.

**Core principle:** **We own the framework and runtime. We reuse the interpreter and browser foundations.**

---

## 1. Ownership Matrix

| Subsystem | Ownership | Notes |
|---|---|---|
| PyFront component system | **PyFront** | `VNode`, `@component`, composition, lifecycle scopes, `ErrorBoundary`, keyed `For`, reusable library |
| Python reactive engine | **PyFront** | `State`, `Computed`, `Effect`, dependency tracking, `batch`, `Context`/`Provider`, cleanup |
| Routing and lifecycle | **PyFront** | `Router`, `Route`, `RouteGroup`, `Outlet`, `Link`, typed params, guards, History API sync |
| Frontend application runtime | **PyFront** | Worker lifecycle, AST module discovery & boundary validation, initialization shell, VDOM patcher |
| Browser interoperability | **PyFront** | `pf.browser.*` Python API wrapping a minimal internal JS bridge (`main.js`, `worker.js`) |
| Python/server communication | **PyFront** | Versioned JSON RPC (`v: 2`), session isolation, origin/token auth, async & threaded handlers |
| 2D/3D Python APIs | **PyFront** | Python scene/drawing/visualization APIs (Phases H–I); may leverage Canvas, SVG, WebGL/WebGPU, Three.js |
| Runtime loading and caching | **PyFront** | `pyfront runtime fetch/verify/status`, SHA-512/SHA-256 verification, self-hosted caching |
| Python interpreter | **Pyodide** | Reused CPython WebAssembly runtime (`314.0.8`) |
| WebAssembly execution foundation | **Existing technology** | Browser Wasm/DOM/CSS/GPU standards; Starlette/Uvicorn/AnyIO on CPython backend |

---

## 2. Current Alignment & Documented Gaps vs. Long-Term Vision

In accordance with engineering governance, implemented capabilities are separated cleanly from planned roadmap items:

- **Implemented Today (Phases A–F):**
  - Core PyFront component/VNode system, Python reactive engine (`State`, `Computed`, `Effect`, `Scope`, `batch`, `on_mount`, `on_cleanup`), `Context`/`Provider`, `ErrorBoundary`, keyed `For`.
  - Browser SPA `Router` (`Route`, `RouteGroup`, `Outlet`, `Link`, typed params, guards, History sync).
  - Browser interoperability (`pf.browser.storage`, `location`, `document`, `clipboard`, `focus`, `sleep`) + minimal internal JS bridge (`main.js`/`worker.js`).
  - Forms & validation (`Form`, `FormState`, `FieldState`), TTL query cache (`use_query`), motion presets (`Transition`), extended UI widgets, CLI (`create`, `check`, `dev --reload`, `runtime fetch|verify|status`), and self-hosted Pyodide `314.0.8` distribution.
- **Planned Gaps Addressed in Phases G–K:**
  - Unified single-file author ergonomics (`@app.page` in Pyodide mode alongside existing explicit `client_file`), Pyodide package dependency loading, runtime diagnostics/profiler, and cross-platform CI matrix (**Phase G**).
  - Browser observers (`ResizeObserver`, `IntersectionObserver`), file interactions, richer streaming/server-to-client push primitives (**Phase G/J**).
  - 2D Canvas/SVG/Chart APIs (**Phase H**) and modular lazy-loaded 3D Three.js/WebGL2/WebGPU APIs (**Phase I**).

---

## 3. Governance Checklist for Future Features

For every new feature or refactor:
1. Check whether the capability already exists in PyFront.
2. Separate PyFront-owned framework layers from underlying interpreter/browser/backend foundations.
3. Avoid thin wrapper lock-in to React, SolidJS, or third-party JS app frameworks.
4. Design coherent, Python-first public APIs and keep JavaScript internal.
5. Verify real browser behavior in Chromium and publish reproducible benchmarks before performance claims.
6. Maintain [development-status.md](development-status.md), ADRs, compatibility notes, and this contract.
