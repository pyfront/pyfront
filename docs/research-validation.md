# Research Validation & Competitive Gap Analysis

> [!NOTE]
> **Historical Phase 0 Record:** Captured at project inception before the Phase D pivot from SolidJS to browser-side Python via Pyodide WebAssembly (`314.0.8`). See [development-status.md](architecture/development-status.md) and [ADR-0007](decisions/ADR-0007-browser-python-runtime.md) for current architecture.

**Phase:** Phase 0 — Research Validation and Architecture\
**Status:** Local audit & competitive synthesis recorded cleanly.

---

## 1. Initial Ecosystem Context

At project inception (2026-12-12), baseline market research and competitive gap synthesis guided the architecture before `pyproject.toml`, packaging, or runtime modules were created.

---

## 2. Research Findings Integration

### Validated Architectural Takeaways

The initial pre-Phase-0 ecosystem research summary (excluded from public distribution) and official upstream framework documentation established core lessons that shaped PyFront's architecture:

1. **Market demand vs. architectural ceiling:** Python developers actively build browser UIs with Streamlit, Gradio, Dash, Panel, NiceGUI, Reflex, Solara, Taipy, Anvil, and Flet, yet frequently hit architectural ceilings around state locality, large-app modularity, custom frontend escape hatches, and production workflows.
2. **Server round-trip latency is a core differentiator:** Script-rerun models (Streamlit) and server-driven UI updates (NiceGUI, Reflex server state) pay network round-trip latency for routine interactions (toggles, tabs, modals, local form input). PyFront must separate **browser-local reactive state** from **explicit server-side Python callbacks**.
3. **Zero-Node runtime for end-users:** Standard Python developers expect `pip install pyfront` and an immediate working dev/run loop without installing or debugging Node.js/npm/Webpack toolchains for ordinary apps.
4. **First-class modular 2D/3D graphics:** Most full-stack Python frameworks treat 3D as an afterthought or external iframe; however, bundling Three.js into every app would bloat initial load. 2D/3D must be optional, lazy-loaded, and browser-rendered via WebGL2 (Three.js) rather than streaming frames from Python.
5. **No hidden magic:** Developers distrust implicit execution magic and opaque generated code. Component trees, state ownership, and client-server communication must have explicit, predictable semantics.

### External Verification Findings (Checked 2026-12-12)
- **External metrics in the research report** (e.g., Streamlit ~22M monthly PyPI downloads / ~46K stars, Gradio ~44K stars, Reflex ~29K stars, NiceGUI ~16K stars, Shiny ~1.8K stars) remain directional context from the supplied report.
- **PyPI exact & related name check (via `https://pypi.org/pypi/<name>/json`, read-only):**
  - `pyfront`: **404 Not Found** (currently unregistered on PyPI; not reserved).
  - `pyfront-ui`: **404 Not Found**.
  - `py-front` / `py_front` (`v0.0.5`): **EXISTS** — an unrelated *"Simple API wrapper for Front"* (Front customer communication platform).
- **GitHub & Trademark overlap check (public web search):**
  - `AugustinVoiMa/frontpy-core` (GitHub): GUI framework repo mentioning "pyfront" in docs/descriptions.
  - `Edybrown/Pyfrontkit` (`PyFrontKit`, GitHub): Python DSL library for generating HTML/CSS views.
  - Historical 1998 academic paper *PyFront: Conversion of Python to C Extension Modules* by Jon Riehl.
  - No major registered USPTO/WIPO trademark found in public search results, though a formal USPTO TESS / WIPO Global Brand Database clearance is still recommended prior to v1 release.
- **Third-party package versions & compatibility** verified against PyPI and npm on 2026-12-12 (documented in [ADR-0006](decisions/ADR-0006-solidjs-v1-vs-v2.md) and `uv.lock` / `package-lock.json`).

---

## 3. Competitive Gap Analysis

| Framework | Core Architecture | State Locality | User Toolchain Required | 2D / 3D Support | Frontend Extensibility | Key Gaps PyFront Addresses |
|---|---|---|---|---|---|---|
| **Reflex** | Python compiles to React + Next.js; FastAPI/Starlette backend | Primarily server-driven state synced over WebSocket | Requires Node/Bun JS build pipeline for apps | Wrappers / custom React libs | Custom React components | Eliminates Node requirement for standard Python apps; introduces true local client signals without server round trips. |
| **NiceGUI** | FastAPI + Vue/Quasar; server-owned elements synced via WebSocket | Server-centric state binding | Python only (prebuilt Vue assets) | Built-in ECharts & Three.js scene | Raw HTML/JS or custom Vue extensions | Adds fine-grained client reactivity, explicit SPA routing/nested layouts, design-token theming without Quasar lock-in, and formal client/server boundary. |
| **Solara** | Python Reacton + ipywidgets + Vue | Python server reactive atoms | Python (Jupyter or Starlette) | Matplotlib, Plotly, ipywidgets | Custom JS/Vue widgets | Avoids ipywidgets coupling; targets standalone production web apps with a smaller, faster SolidJS runtime. |
| **Taipy** | Data-pipeline/scenario engine + React UI | Server-driven scenario/state | Python only | Charts / scenario visuals | Custom React/HTML | Focuses on general-purpose full-stack & interactive 2D/3D web apps rather than opinionated data-pipeline orchestration. |
| **Streamlit / Gradio / Dash / Panel / Shiny** | Script rerun (Streamlit), ML blocks (Gradio), React callbacks (Dash), Bokeh/Panel, R-style reactive (Shiny) | Server-driven (rerun or callback) | Python only (except custom Dash React components) | Charting wrappers (Plotly/Bokeh/Altair); minimal native 3D scene graph | Limited / boilerplatey custom components | Delivers genuine SPA routing, fine-grained local reactivity, non-blocking async concurrency, and composable UI primitives. |
| **Anvil** | Visual IDE + Skulpt Python-to-JS compiler + server RPC | Client Python (Skulpt) + Server RPC | Proprietary platform / self-hosted runtime | Canvas / JS interop | HTML/JS forms | Pure library-first open-source workflow (`pip install`), local IDE/Git native, modern TypeScript + SolidJS performance instead of Skulpt. |
| **Flet** | Python server driving Flutter client (CanvasKit/Skia) | Server-driven control tree | Python (+ Flutter build for native) | Flutter Canvas | Limited to Flutter web model | Uses native web DOM/CSS/WebGL2 standards: better SEO/accessibility, standard CSS theming, native browser text/forms, and Three.js ecosystem. |

---

## 4. PyFront's Concrete Differentiation

PyFront is positioned as a **Python-native full-stack web application framework** built around five deliberate architectural choices:

1. **Zero-Node End-User Experience:** Framework developers compile the TypeScript + SolidJS runtime with Vite into prebuilt ESM assets bundled inside the Python package. Standard Python developers run `pip install pyfront` and never touch `npm` or `node_modules`.
2. **Explicit Two-Tier State Model:** `pf.signal()` lives and updates in the browser (SolidJS signal) with safe declarative client actions (`sig.set(...)`, `sig.toggle()`, `pf.expr(...)`), eliminating server round trips for local UI state. Server work uses explicit Python callbacks (`pf.server_action` / callables) over a typed WebSocket protocol.
3. **Targeted Patch Protocol (No Full-Tree Reruns):** Server callbacks emit compact, targeted DOM/signal patches (`set_signal`, `set_prop`, `replace_node`, `insert_child`, `remove_child`, `stream_chunk`) instead of re-executing or re-serializing entire pages.
4. **Native ASGI & Python Ecosystem Interop:** Built directly on Starlette + Uvicorn, allowing seamless mounting alongside FastAPI, SQLAlchemy, Pydantic, PyTorch, NumPy, and standard Python async libraries without proprietary wrappers.
5. **Modular, Lazy-Loaded 2D & 3D Graphics:** Core apps ship a minimal runtime without Three.js or charting bundles. `pf.Scene3D` / `pf.View3D` dynamically load Three.js (WebGL2) on demand in the browser and execute at native `requestAnimationFrame` speed.
