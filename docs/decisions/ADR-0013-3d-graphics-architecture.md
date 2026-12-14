# ADR-0013: PyFront Python-Native 3D Graphics Architecture (`pyfront.graphics3d`)

- **Status:** Accepted (Phase H4.0)
- **Date:** 2026-12-14
- **Authors:** PyFront Architecture & Graphics Engineering
- **Related:** [ownership-contract.md](../architecture/ownership-contract.md), [ADR-0011](ADR-0011-2d-graphics-architecture.md), [ADR-0012](ADR-0012-svg-architecture.md)

---

## Context

Phase H4 adds interactive hardware-accelerated 3D graphics (`pyfront.graphics3d`) to PyFront while keeping 2D Canvas (`pyfront.graphics`) and native SVG (`pyfront.svg`) intact and independent. Because application Python executes in Pyodide `314.0.8` inside a Web Worker while WebGL contexts live on the browser main thread, architectural boundaries between PyFront's Python framework and the underlying rendering engine must be explicit.

## Decision

1. **Three.js `0.187.0` (`MIT`) as Internal WebGL Backend Only:**
   - PyFront uses pinned upstream **Three.js `0.187.0`** (`registry.npmjs.org/three/-/three-0.187.0.tgz`, MIT license) strictly as a low-level main-thread rendering engine inside `bridge/graphics3d.js`.
   - PyFront owns all public APIs, developer ergonomics, `View3D`, scene graphs, transforms, materials, lights, cameras, controls, interaction events, asset loading APIs, animation orchestration, and resource lifecycle semantics. Application developers write Python only and never import Three.js directly.
   - Building a custom WebGL2/GLSL engine from scratch is explicitly rejected to keep focus on Python framework reliability and browser compatibility.

2. **Worker vs. Main-Thread Split & Batched Protocol:**
   - **Pyodide Web Worker (Python):** Owns `Scene`, `Object3D`, `Group`, `Mesh`, `Line`, `Points`, `InstancedMesh`, geometry/material/light/camera state, stable object IDs (`obj3d_...`), animations/event handlers, and batched `view3d_ops` emission.
   - **Browser Main Thread (`bridge/graphics3d.js` + Three.js):** Lazy-loaded only when a `View3D` component mounts; owns `THREE.WebGLRenderer`, GPU VAOs/VBOs/textures, `OrbitControls` / `TransformControls` pointer tracking, `Raycaster` object picking, `GLTFLoader` decoding, `ResizeObserver`, visibility pause, and WebGL context loss/restoration handling.
   - **Zero Per-Frame Python Round Trips:** Continuous camera orbiting and `pf.animate()` 3D tweens execute inside browser `requestAnimationFrame` without waking the Pyodide Worker on every frame. Large geometry vertex/index buffers use transferable `ArrayBuffer` binary messages rather than JSON arrays.
   - **Demand-Based Rendering:** Static scenes render on demand (initial mount, incremental patch, viewport resize, active camera damping/controls, or active browser animation) and stop spinning when idle.

3. **Self-Hosted Zero-CDN Runtime Asset Packaging (`pyfront runtime`):**
   - Core PyFront wheel (`pyproject.toml`) keeps **zero** mandatory JS/Three.js bundle bloat (~2.4 MB saved from core wheel).
   - `pyfront runtime fetch --three` / `verify --three` / `status --three` downloads the pinned npm tarball, verifies both official `dist.integrity` SHA-512 (`sha512-Qiu7R+Cmh8CstZsY1uJOSWnVlfo7ZtNLV7mF8Jltk3LB3AtDu9cRZlcnRKkAk8Y4z6KKw35z7Y7Urd7jWY8etA==`) and per-file SHA-256 digests into `.pyfront/runtime/three/0.187.0/` (or user cache), and writes `.pyfront-three-runtime.json`.
   - Curated self-hosted runtime set (total `2,401,771` bytes uncompressed across 9 files): `LICENSE`, `package.json`, `build/three.module.js`, `build/three.core.js`, `examples/jsm/controls/OrbitControls.js`, `examples/jsm/controls/TransformControls.js`, `examples/jsm/loaders/GLTFLoader.js`, `examples/jsm/utils/BufferGeometryUtils.js`, `examples/jsm/utils/SkeletonUtils.js`.
   - `server.py` serves `/_pyfront/three/0.187.0/*` directly from verified local files with strict MIME types and immutable caching, resolving bare `'three'` ESM specifiers inside served `examples/jsm/*.js` HTTP responses while keeping disk files byte-exact for SHA-256 verification and keeping strict CSP (`script-src 'self' 'wasm-unsafe-eval'`).

## Consequences

- Non-3D PyFront applications incur zero Three.js download, parse, or WebGL startup overhead.
- Offline applications work without third-party CDN access once Pyodide and Three.js assets are fetched locally.
- Future WebGPU progressive enhancements can swap backend internals behind the same Python scene graph without breaking application code.
