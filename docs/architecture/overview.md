# PyFront Architecture Overview (Phase 1 Historical Baseline)

> [!NOTE]
> **Historical Phase 1 Reference:** This document describes the initial Phase 1 Starlette + TypeScript/SolidJS architecture (`runtime="legacy"`). Current default PyFront applications execute Python frontend logic directly inside a dedicated **Pyodide `314.0.8` Web Worker** through a minimal native DOM/Canvas/SVG/WebGL bridge; see [python-frontend-runtime.md](python-frontend-runtime.md), [ownership-contract.md](ownership-contract.md), and [legacy-solidjs.md](legacy-solidjs.md).

**Core Philosophy:** *Python defines the application. The browser owns the frontend.*

PyFront splits responsibilities cleanly across the network boundary so developers write idiomatic Python while users experience native browser responsiveness.

```mermaid
flowchart LR
    subgraph Python["Python ASGI Process (Starlette + Uvicorn)"]
        APP["pf.App & Router"]
        COMP["Component Tree Serializer"]
        SESS["Isolated Session Store"]
        ACT["Async / Threaded Callbacks"]
        APP --> COMP
        APP --> SESS
        SESS --> ACT
    end

    subgraph Wire["PyFront Protocol v1"]
        HTTP["GET / & /_pyfront/bootstrap"]
        WS["WS /_pyfront/ws (Patches & Events)"]
    end

    subgraph Browser["Browser Runtime (TypeScript + SolidJS)"]
        BOOT["Bootstrap & Signal Store"]
        AST["Safe Expr & Action Evaluator"]
        REN["SolidJS Fine-Grained Renderer"]
        CSS["Design Token CSS"]
        OPT["Lazy Modules (Phase 3/4: Charts, Three.js)"]
        BOOT --> REN
        AST --> REN
        CSS --> REN
        REN -. "dynamic import()" .-> OPT
    end

    COMP --> HTTP
    HTTP --> BOOT
    ACT <--> WS
    WS <--> BOOT
    REN -- "Local ClientAction" --> AST
    REN -- "Server Event" --> WS
```

---

## 1. Monorepo Package Layout & Module Boundaries

Directories are created incrementally as each phase is implemented (no empty placeholder packages):

```text
pyfront/
├── pyproject.toml                  # Python package & dev tooling config
├── LICENSE                         # Apache License 2.0
├── docs/
│   ├── research-validation.md
│   ├── protocol.md
│   ├── roadmap.md
│   ├── risk-register.md
│   ├── decisions/                  # ADRs
│   └── architecture/               # Subsystem specifications
├── packages/
│   ├── python/pyfront/
│   │   ├── __init__.py             # Curated public API surface
│   │   ├── core/                   # Element IR, App, Context, Errors (Phase 1)
│   │   ├── reactive/               # Signal, Expr AST, ClientAction (Phase 1)
│   │   ├── components/             # Built-in UI components (Phase 1+)
│   │   ├── styling/                # Theme & design token config (Phase 1+)
│   │   ├── protocol/               # Wire v1 schemas & validation (Phase 1)
│   │   ├── server/                 # Starlette ASGI app, SessionStore, WS (Phase 1)
│   │   ├── cli/                    # pyfront dev/build/create/check (Phase 1+)
│   │   ├── router/                 # Multi-page, nested layouts, guards (Phase 2)
│   │   ├── forms/                  # Validation, field errors, Pydantic (Phase 2)
│   │   ├── motion/                 # Animation descriptors (Phase 3)
│   │   ├── graphics/               # SVG, Canvas, Chart adapters (Phase 4)
│   │   ├── three/                  # Three.js Scene3D / View3D (Phase 4)
│   │   ├── testing/                # Pytest test harness helpers (Phase 2)
│   │   └── assets/                 # Prebuilt Vite ESM dist bundled in wheel (Phase 1)
│   └── frontend/                   # TypeScript + SolidJS + Vite source
│       ├── package.json
│       ├── tsconfig.json
│       ├── vite.config.ts
│       └── src/
│           ├── index.ts            # Runtime entrypoint
│           ├── protocol/           # Wire types, WS client, patch applier
│           ├── reactive/           # Signal registry & safe AST evaluator
│           ├── renderer/           # SolidJS dynamic tree renderer
│           ├── components/         # Core UI component implementations
│           ├── styles/             # tokens.css, base.css, components.css
│           └── (three/, graphics/) # Added in Phase 4 as lazy chunks
├── examples/                       # Runnable verified example apps
├── tests/                          # Python unit, integration, security & E2E tests
└── benchmarks/                     # Reproducible comparative benchmark harness
```

### Dependency Direction Rules (No Circular Imports)
- `protocol` and `reactive` depend only on standard library + typing.
- `core` depends on `protocol` and `reactive`.
- `components` and `styling` depend on `core` and `reactive`.
- `server` depends on `core`, `protocol`, `reactive`, `router` (Phase 2+), and Starlette/Uvicorn.
- `cli` depends on `server` and `core`.
- `three` and `graphics` are optional leaf modules that depend only on `core` and `reactive`.

---

## 2. Zero-Node End-User Distribution Strategy

1. During framework build (`npm run build` in `packages/frontend`), Vite outputs deterministic hashed/manifested ESM assets into `packages/python/pyfront/assets/`.
2. `pyproject.toml` includes `pyfront/assets/**` inside the built Python wheel.
3. When a developer installs `pyfront-web` via `pip install pyfront-web` (`import pyfront`) and runs `pyfront dev` or `uvicorn app:asgi`, Starlette serves the prebuilt assets from `importlib.resources` (`pyfront.assets`) under `/_pyfront/assets/`.
4. Node.js is **only** required for PyFront framework contributors or Phase 3+ developers compiling custom TypeScript extensions.

---

## 3. Security Baseline

| Threat | Mitigation Built into Architecture |
|---|---|
| **XSS / Script Injection** | All text nodes render via DOM text bindings (`textContent`), never `innerHTML`. Custom raw HTML (Phase 3+) requires an explicit `unsafe_raw_html` opt-in with CSP guidance and optional sanitization. |
| **Arbitrary Code Execution** | Client expressions use a finite JSON AST (`Expr`) evaluated by a whitelisted interpreter — never `eval()` or `new Function()`. |
| **Cross-Site WebSocket Hijacking (CSWSH)** | WebSocket upgrade checks `Origin` against allowed hosts and requires a cryptographically random `session_token` (`secrets.token_urlsafe(32)`). |
| **Unauthorized Callback Invocation** | Server events dispatch strictly through handler IDs registered in that specific `Session`'s active component tree. |
| **Session Leakage** | Every browser tab/connection receives an isolated `Session` instance; global mutable state is discouraged and never shared implicitly by the framework. |
| **Payload / Upload DoS** | WebSocket incoming frames enforce a configurable max byte limit (default 1 MB); HTTP upload endpoints (Phase 3) enforce max file size and MIME/path safety. |
| **Sensitive Error Leakage** | Production mode (`debug=False`) returns sanitized error IDs and generic messages to clients while logging full tracebacks server-side. |

---

## 4. Accessibility Baseline

Every core PyFront component targets WCAG 2.1 AA fundamentals from Phase 1 onward:
- Semantic HTML elements (`<h1>`–`<h6>`, `<button type="button">`, `<label for=...>`, `<main>`, `<nav>`).
- Keyboard navigation and visible `:focus-visible` outlines using design tokens.
- Proper `aria-*` attributes for interactive states (`aria-invalid`, `aria-describedby`, `aria-live` for status/toasts, `role="dialog"` + focus trap for Phase 2 modals).
- Built-in `@media (prefers-reduced-motion: reduce)` handling in `base.css`.
