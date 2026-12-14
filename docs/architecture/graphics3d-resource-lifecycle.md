# PyFront 3D Resource Ownership & Lifecycle Management

**Status:** Implemented (Phase H4.1)\
**Primary Modules:** [core.py](../../packages/python/pyfront/browser_runtime/client/graphics3d/core.py), [graphics3d.js](../../packages/python/pyfront/browser_runtime/bridge/graphics3d.js)

---

## 1. Shared Reference Counting (Python & WebGL)

Multiple `Mesh`, `Line`, and `Points` objects can share the same `BufferGeometry` and `Material3D` instances cleanly without duplicating GPU buffers:

- **Python Side:** `_RenderableObject3D` retains `_geometry._retain()` and `_material._retain()` on construction and increments/decrements reference counts on `geometry = ...` / `material = ...` replacement or `obj.dispose()`.
- **Browser Side (`graphics3d.js`):** `geometryRefs` and `materialRefs` track active Three.js user counts per ID. `releaseGeom(id)` / `releaseMat(id)` calls Three.js `.dispose()` and removes GPU entries **only when active references hit `0`**.

---

## 2. Lifecycle States & Idempotent Disposal

- `Object3D.lifecycle_state` tracks `"created"` -> `"attached"` / `"mounted"` -> `"disposed"`.
- Calling `mesh.dispose()`, `scene.dispose()`, `geometry.dispose()`, or `view.dispose()` multiple times is safely idempotent (no double-disposal crashes).
- Unmounting `View3D` triggers its reactive `Scope.on_cleanup`, emitting `dispose` to `graphics3d.js`, disconnecting `ResizeObserver` / visibility / context listeners, freeing geometries, materials, and `WebGLRenderer`.
- WebGL context creation failure or `webglcontextlost` renders `.pf-3d-fallback`, notifies Python `on_error` / `on_context_lost`, and handles `webglcontextrestored` cleanly without terminating the PyFront Worker.
