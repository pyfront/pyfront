<p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/pyfront-symbol-white-transparent.png" />
    <source media="(prefers-color-scheme: light)" srcset="assets/brand/pyfront-symbol-black-transparent.png" />
    <img alt="PyFront" src="assets/brand/pyfront-symbol-black-transparent.png" width="56" />
  </picture>
</p>

# PyFront Documentation Index

Complete documentation map for the **PyFront `0.1.0a2` alpha candidate** (`Apache-2.0`). This candidate has not been published; the latest PyPI version remains `0.1.0a1`.

> **Current Architecture vs Legacy Notes:** PyFront's default runtime executes Python UI code in browser WebAssembly (**Pyodide `314.0.8`** inside a Web Worker) paired with a minimal internal JS DOM/Canvas/SVG/WebGL bridge. Phase 1 SolidJS architecture specs ([overview.md](architecture/overview.md), [component-model.md](architecture/component-model.md)) are retained for historical reference alongside [legacy-solidjs.md](architecture/legacy-solidjs.md).

## Getting Started, Authoring & Runtime
- [Getting Started & Installation](guides/getting-started.md) — Install `pyfront-web`, scaffold an app, run `pyfront dev` (auto-setup) or `pyfront setup`, and understand dependency classes
- [Application Structure & Client/Server Separation](guides/application-structure.md) — Single-file `@app.page` + `@app.server` vs. modular `client/` bundles ([client-server-execution-model.md](architecture/client-server-execution-model.md))
- [Python Frontend Runtime Architecture](architecture/python-frontend-runtime.md) — Dedicated Pyodide Web Worker bootstrap, snapshots, and worker lifecycle
- [State, Components, Routing, Lifecycle & Forms](guides/multipage-forms-and-components.md) — `State`, `Computed`, `Effect`, `Router`, nested `Outlet`, `on_mount`, `ErrorBoundary`, `Form`, and `use_query` ([component-runtime.md](architecture/component-runtime.md), [state-model.md](architecture/state-model.md))
- [Browser Interoperability, Files & Observers](guides/browser-files.md) — Native storage, clipboard, uploads, observers, and DOM events ([browser-interop.md](architecture/browser-interop.md), [protocol.md](protocol.md))
- [Debugging & Diagnostics](guides/debugging.md) — Read-only `pyfront doctor` checks, `pyfront check`, troubleshooting caches/locks, and browser tracebacks
- [Offline Applications & Dependency Management](guides/offline-applications.md) — `pyfront setup`, `--offline`, `--locked` vs `--frozen`, `pyfront.toml`, and project-local caches

## API & Graphics Tutorials (2D Canvas, Native SVG, 3D)
- [Public Python API Reference](api/public-api-reference.md) — Verified exports across `pyfront`, `pyfront.graphics`, `pyfront.svg`, `pyfront.graphics3d`, and `pyfront.cli`
- [2D & 3D Graphics Tutorials](graphics/2d-and-3d-tutorials.md) — Runnable examples for Canvas, SVG, 3D scenes, materials/lighting, cameras/controls, picking, GLTF models, animation, and `InstancedMesh`
- **Graphics Subsystems:** [2D Canvas](architecture/graphics-2d.md) | [Native SVG](architecture/svg-graphics.md) | [2D Interaction Engine](architecture/graphics-interaction-engine.md) | [Animation](architecture/graphics-animation.md) | [3D Scene Graph](architecture/graphics3d-scene-graph.md) | [Materials](architecture/graphics3d-materials.md) | [Textures](architecture/graphics3d-textures.md) | [Lighting](architecture/graphics3d-lighting.md) | [Shadows](architecture/graphics3d-shadows.md) | [Environment](architecture/graphics3d-environment.md) | [Cameras & Controls](architecture/graphics3d-cameras-controls.md) | [3D Raycasting & Events](architecture/graphics3d-interaction.md) | [GLTF, Animation & Instancing](architecture/graphics3d-assets-animation.md)

## Packaging, Deployment & Architecture Decisions
- [Packaging, Deployment & SSR/SEO Status](deployment/website-and-seo-readiness.md) — Wheel/sdist deployment and honest static/SSR boundaries
- [Architecture Ownership Contract](architecture/ownership-contract.md) & [ADRs (ADR-0001 to ADR-0013)](decisions/ADR-0013-3d-graphics-architecture.md)
- [Roadmap](roadmap.md), [Development Status](architecture/development-status.md), & [Risk Register](risk-register.md)

## Research, Benchmarks & Release Readiness
- [Benchmarks & Validation](research/benchmarking-results.md) | [H4.2 Benchmarks](research/h4-2-material-benchmarks.md) | [H4.3–H4.6 Validation](research/h4-3-to-h4-6-validation.md)
- [License Audit & Inventory](release/license-audit.md) | [Apache 2.0 License Decision](release/license-decision.md)
- [Release Notes (`CHANGELOG.md`)](../CHANGELOG.md) | [Security Audit](release/security-audit.md) | [Browser & OS Compatibility Matrix](release/browser-compatibility.md)
- [Release Readiness Audit](release/release-readiness-audit.md) | [Release Readiness Report](release/release-readiness-report.md) | [Final License & Documentation Report](release/license-and-documentation-report.md) | [Pre-Publication Git & CI Checklist](release/pre-publication-checklist.md)
