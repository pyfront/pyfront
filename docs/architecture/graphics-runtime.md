# 2D & 3D Graphics Architecture (Phase C)

**Status:** Recommended Architecture (Modular, Lazy-Loaded, Browser GPU-Owned)

---

## 1. Core Principle: Python Controls State; Browser Owns Pixels & Frames

Pyodide (`~80 ms` for 250k Python ops) must **never** be put inside a 60fps per-pixel or per-frame Three.js render loop. Instead:
- **Python (`pf.Scene3D`, `pf.Canvas2D`, `pf.Chart`)** defines scene graphs, geometry/material props, camera targets, data arrays, and object click/selection handlers.
- **Browser Main Thread** runs native SVG, HTML5 Canvas 2D, and lazy-loaded **Three.js (WebGL2, optional WebGPU later)** at full native `requestAnimationFrame` speed.
- **Heavy Python numerical/mesh data (Phase 4+):** Uses `Uint8Array` / `Float32Array` buffer transfers across `postMessage` (zero-copy `Transferable` `ArrayBuffer`) instead of JSON arrays of floats.

---

## 2. Modular Lazy-Loading Guarantee
- Ordinary 2D/form/SaaS apps download **zero** Three.js or charting bytes.
- Only when the Worker sends a `mount` patch containing `type: "View3D"` or `type: "Chart"` does the main-thread bridge execute `await import("./chunks/three-adapter.js")`, fetching Three.js on demand.

---

## 3. 2D & 3D Capabilities Roadmap (Preserved from Master Spec)
- **2D:** Reactive `<svg>` elements (`pf.Svg`), `<canvas>` command buffer / `OffscreenCanvas` option (`pf.Canvas2D`), and adapter hooks for ECharts/Plotly without reinventing charting libraries.
- **3D (`pf.Scene3D`, `pf.View3D`):** `PerspectiveCamera`, `Mesh`, `Box`, `Sphere`, `Material`, `DirectionalLight`, `AmbientLight`, `PointLight`, `GLTFModel` (async loader + Draco/KTX2 optional), `OrbitControls`, `InstancedMesh`, raycast picking events forwarded back to Python handlers (`on_object_click`), and deterministic `.dispose()` cleanup on unmount.
