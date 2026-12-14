# PyFront Development Status (`0.1.0a0` Alpha)

PyFront executes frontend application logic in CPython compiled to WebAssembly (**Pyodide `314.0.8`** inside a dedicated Web Worker), while a minimal internal JavaScript bridge renders native DOM elements, 2D Canvas, native SVG, and WebGL2 scenes via **Three.js `0.187.0`**. Ordinary applications require zero React, SolidJS, manual DOM JavaScript, or Node toolchains.

## Completed Subsystems

- **Core Runtime & Dependencies (Phases D, E, G1–G3):** Web Worker Pyodide bootstrap, `PF_SNAP_V1` IndexedDB warm snapshot caching (`~794–976 ms` warm reload on desktop Chromium vs `~4.9–5.8 s` cold Wasm boot), versioned JSON/Binary WebSocket RPC, AST client/server execution boundary checks, recursive client bundle discovery, `pyfront.toml` + `pyfront.lock.json` browser dependency locking, SHA-512/SHA-256 runtime asset verification, and CLI commands (`create`, `dev`, `check`, `deps`, `doctor`, `profile`, `info`, `runtime`).
- **Component Model, Reactivity, Routing & Browser APIs (Phase F):** PyFront-owned `State`, `Computed`, `Effect`, `Scope` disposal, VDOM patching (`For`, `Show`, `Dynamic`, `ErrorBoundary`), `Form`/`FieldState`, `use_query`, nested layouts with persistent `Outlet` & route guards, browser file/upload handling, clipboard, storage, and observers.
- **2D Graphics Engine (Phases H1–H3):**
  - `pyfront.graphics`: Binary-packed retained Canvas 2D shapes, gradients, shadows, transforms, spatial hash hit testing, freehand drawing, PNG export, and 60fps browser `rAF` `Animation`.
  - `pyfront.svg`: Native SVG DOM model, `64x64` spatial hash index, strict XML sanitizer (`svg_io.py`), SVG/PNG export, and shared interactive `EditorController` / `SelectionManager` / `LayerManager` / `HistoryManager` workspace primitives.
- **3D Graphics Engine (Phases H4.0–H4.6):**
  - `pyfront.graphics3d`: Scene graph (`Scene`, `Object3D`, `Group`, `Mesh`, `Line`, `Points`), 3D math (`Vector3`, `Euler`, `Quaternion`, `Matrix4`), binary `BufferGeometry`, `StandardMaterial` (PBR), `BasicMaterial`, `PhongMaterial`, `NormalMaterial`, procedural/file `Texture` & `DataTexture`, 5 light types + opt-in `ShadowConfig`, `Fog`/`FogExp2`, `RendererConfig`, `PerspectiveCamera`/`OrthographicCamera`, `OrbitControls`/`TransformControls`, `Ray3`/browser raycast picking (`PointerEvent3D`), `Model3D` GLTF/GLB loader (`make_minimal_glb`), native `rAF` `Animation3D`, and single-draw-call `InstancedMesh` (`10,000` cubes + animated mesh rendered in `2` draw calls).
- **Packaging & Open-Source Governance:** Apache License 2.0 (`LICENSE`), complete attribution (`THIRD_PARTY_NOTICES.md`, [license-audit.md](../release/license-audit.md)), PEP 561 `py.typed`, clean wheel + sdist isolation tests, and GitHub Actions CI/release workflows.

## Known Pre-Beta Verification Gaps

- **Multi-OS & Browser Coverage:** Tested on Windows 11 (`Chromium`, Chrome, Edge, headless Firefox Marionette, Pixel 7 mobile emulation; core unit suite on WSL Linux). macOS, Safari/WebKit, and physical mobile devices remain unverified.
- **SSR / SSG & Website Hosting:** Initial routes serve `_render_pyodide_shell` before Worker hydration ([website-and-seo-readiness.md](../deployment/website-and-seo-readiness.md)); HTML SSR/SSG belongs to future milestones on the [roadmap](../roadmap.md).
- **Networked Advisory & Package Checks:** `pytest -m online` CDN fetch, `pip-audit`, online `npm audit`, and POSIX `uvloop` `.dist-info` checks are configured for networked CI validation.
