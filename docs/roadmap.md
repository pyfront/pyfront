# PyFront Development Roadmap

PyFront is built vertically in functional, tested milestones. No milestone is marked complete until its real runtime behavior is verified via automated tests (including Chromium Playwright browser tests).

---

## Phase 0–D: Research, Pivot & Core Python-Native Runtime *(Completed)*
- **Phase 0–1 (Archived Baseline):** Evaluated SolidJS `1.9.x` + Starlette ASGI vertical slice (`examples/hello-world/`, preserved as `pyfront.legacy` / `runtime="legacy"` with `DeprecationWarning`).
- **Phase A–C (Architecture Pivot):** Prototyped and benchmarked Pyodide `314.0.8` (Main Thread & Web Worker), MicroPython `1.29.0-6`, and Transcrypt `3.9.4`; selected **Pyodide 314.0.8 in a dedicated Web Worker** + **CPython ASGI** + **minimal internal JS DOM bridge** ([ADR-0007](decisions/ADR-0007-browser-python-runtime.md), [ADR-0008](decisions/ADR-0008-execution-boundaries.md), [ADR-0009](decisions/ADR-0009-browser-interop.md)).
- **Phase D (Working Core):** Implemented `browser_runtime/`, static AST boundary guard, self-hosted `.wasm`/`.mjs` serving, Version 2 WS RPC, 11 core `VNode` components, and `examples/hello-world-py/`.

## Phase E: Distribution, Startup Hardening & Legacy Archival *(Completed)*
- `pyfront runtime fetch|verify|status` with SHA-512/SHA-256 verification and zero-npm wheel installs (originally validated under `0.1.0a0`; canonical distribution now `pyfront-web`).
- Clean outside-repository `.whl` installation test verified in Chromium (`python 3.11`).
- Recursive client import discovery (`collect_client_bundle`) with cycle/missing-module detection and server isolation.
- Startup optimization reducing Cold TTI (`6,100 ms -> 5,360 ms`) and Warm TTI (`5,630 ms -> 4,161 ms`).
- Host CPython 3.14 / 3.11 + Browser Pyodide compatibility and security hardening tests.
- Promoted `runtime="pyodide"` as default and moved legacy SolidJS UI exports to `pyfront.legacy`.

## Phase F: Full Multipage Python-Native Frontend Foundation *(Completed)*
- **Routing & Layouts:** `Router`, `Route`, `RouteGroup`, `Outlet`, `Link`, `navigate`, `use_route`, `use_params`, `use_search_params`, typed params (`int`, `float`, `str`, `path`), route guards + redirects, 404 handling, History `pushState`/`popstate`, and persistent nested layouts.
- **Lifecycle, Context & Error Handling:** `on_mount`, `on_cleanup`, `create_context`/`Provider`/`use_context`, `ErrorBoundary` with `reset()`.
- **Forms & Data Fetching:** `Form`, `FieldState`, `FormState`, validators (`required`, `min_length`, `email_validator`), `use_query` TTL cache, `invalidate_query`.
- **Extended Components & Styling:** `@component`, `For` (keyed `insert_child`/`remove_child`), `Dynamic`, `Grid`, `Divider`, `Badge`, `Alert`, `Spinner`, `Progress`, `Textarea`, `Checkbox`, `Select`, `Switch`, `Tabs`, `Modal`, `ToastContainer`/`push_toast`, `Table`, `Navigation`, `Sidebar`, `Transition` motion presets, responsive CSS breakpoints, `CustomElement` allowlisted escape hatch.
- **CLI & Reference App:** `pyfront create`, `pyfront check`, `pyfront dev --reload`, and full multipage SaaS console example (`examples/multipage-app/`) verified end-to-end in Chromium.

## Phase G — Runtime Maturity *(Completed)*
- **Focus:** Self-hosted `pyfront.toml` / `pyfront.lock.json` browser dependency management, `PF_SNAP_V1` IndexedDB memory snapshots, single-file `@app.page` + `@app.server` ergonomics, `pyfront doctor`, `pyfront profile`, `pyfront create` templates, streaming RPC, and cross-browser support (`Chrome`, `Edge`, `Firefox`, `Pixel 7`).

## Phase H1–H3 — Native 2D Canvas, SVG, Hardening & Interaction Framework *(Completed)*
- **Focus:** Python-owned retained Canvas (`pyfront.graphics`), native DOM SVG (`pyfront.svg`), `64x64` spatial hash indexing across Canvas and SVG, shared `Matrix2D`/`ViewportTransform`/`SelectionManager`/`LayerManager`/`EditorController`/`HistoryManager`, zero-per-frame-IPC rAF `Animation`, and interactive Playground + Vector Editor reference apps.

## Phase H4 — Python-Native 3D Graphics Engine *(H4.0–H4.6 Complete)*
- **Completed:** Pinning & SHA-512/SHA-256 verification of self-hosted Three.js `0.187.0` (`pyfront runtime fetch --three`), `ADR-0013`, H4.0 `View3D` WebGL cube proof, `Vector3`/`Euler`/`Quaternion`/`Matrix4`, validated 3D primitive & binary `BufferGeometry` pipeline, nested hierarchy/reparenting, shared-resource ref counting, H4.2 PBR/Basic/Phong/Normal materials, `DataTexture` & lighting/shadows/fog/tone mapping, H4.3 `PerspectiveCamera`/`OrthographicCamera` + `OrbitControls`/`TransformControls`, H4.4 `Ray3`/`raycast_scene`/`Selection3D` & browser pointer picking, H4.5 `/assets/` serving, `Texture.from_file`/`from_bytes`, & GLTF/GLB `Model3D`, H4.6 60fps browser `Animation3D` timelines & binary `InstancedMesh`, plus `examples/3d-scene-graph/`, `examples/3d-material-lab/`, `examples/3d-lighting-studio/`, and `examples/3d-interactive-playground/`.
- **Remaining Follow-up (H4.7 Showcase Polish / Future WebGPU):** Additional showcase polish (Product Configurator, dedicated Interactive Scene templates) and future WebGPU progressive renderer backend behind existing Python scene APIs.
- **Bundle Guarantee:** Three.js `0.187.0` stays outside the core wheel (`pyfront runtime fetch --three`) and lazy-loads only when `View3D` mounts.

## Phase J — Distribution Hardening & Developer Ecosystem *(In Progress — Release Infrastructure Complete; Ecosystem Tooling Planned)*
- **Completed (J0–J1.2 Distribution & Release Hardening):** Adopted Apache License 2.0 (`LICENSE`, `THIRD_PARTY_NOTICES.md`), established canonical distribution name `pyfront-web` (`import pyfront` and `pyfront` CLI unchanged), completed live `pip-audit`/`npm audit` and `uvloop` license checks, and hardened OIDC Trusted Publishing in [.github/workflows/release.yml](../.github/workflows/release.yml).
- **Planned:** Component authoring toolkit, plugin system, production build/serve CLI upgrades (`pyfront build`, `pyfront start`), profiler/devtools UI, custom theme authoring, backend/framework integrations, deployment adapters, and runnable example gallery.

## Phase K — Automatic Provisioning Complete; Stable `1.0` Criteria Ongoing
- **Completed (K1.1–K1.3.2 Provisioning, CLI & CI Hardening through `61e19c1`):** Cross-process file locking (`pyfront.provisioning`), atomic runtime/wheel/lockfile caches, AST `Three.js` auto-detection, `pyfront setup` CLI, automatic first-run provisioning in `pyfront dev` (`--offline`/`--no-auto-setup`/`--locked`/`--frozen`), upgraded read-only `pyfront doctor`, official brand logos & repository banner (`docs/assets/brand/`), live online isolated-wheel verification, and CI-safe brand asset tests.
- **Remaining Stable `1.0` Exit Criteria (Pre-Beta/GA):** Multi-OS Safari/WebKit browser E2E & physical mobile device coverage; stable versioned API freeze; multi-worker `SessionStore` backends; SSR/SSG story; published cross-platform reproducible benchmarks.
