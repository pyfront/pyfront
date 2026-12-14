# PyFront 3D Scene Graph Architecture (`pyfront.graphics3d`)

**Status:** Implemented (Phase H4.1)\
**Primary Modules:** [core.py](../../packages/python/pyfront/browser_runtime/client/graphics3d/core.py), [graphics3d.js](../../packages/python/pyfront/browser_runtime/bridge/graphics3d.js)

---

## 1. Ownership & Identity Model

PyFront owns the public scene graph (`Scene` / `Scene3D`, `Object3D`, `Group`, `Mesh`, `Line`, `Points`, `AxesHelper`, `GridHelper`, lights, cameras, and `View3D`). Three.js (`0.187.0`, self-hosted MIT) lives strictly behind the browser main-thread bridge (`bridge/graphics3d.js`).

Every Python `Object3D` receives a deterministic, stable string identifier (`id`, e.g. `mesh_1`, `group_2`). The browser bridge maintains `objectMap: Map<string, THREE.Object3D>` so property mutations, reparenting, visibility toggles, and geometry/material swaps update the **existing** Three.js object reference without recreating DOM nodes or WebGL objects.

---

## 2. Parent-Child Hierarchy & Reparenting

- **Ordered Children:** `parent.add(*objs)`, `parent.insert(index, obj)`, and `parent.remove(obj)` preserve deterministic child ordering.
- **Cycle Prevention:** `_check_no_cycle()` walks ancestors up to root and raises `ValueError` if an object attempts to attach an ancestor or itself.
- **Single-Parent Guarantee:** Attaching an object to a new parent detaches it cleanly from its previous parent. When both parents belong to the same mounted `Scene`, PyFront emits an atomic `reparent_object` operation instead of removing and rebuilding the Three.js subtree.
- **Query Helpers:** `scene.find_by_id(id)`, `scene.find_by_name(name)`, and `traverse(fn)`.

---

## 3. Incremental Synchronization Protocol

Mutations on mounted Python objects emit batched `view3d_ops` operations:

- `add_object` / `remove_object` / `reparent_object`
- `update_object` (`position`, `rotation`, `quaternion`, `scale`, `visible`, `render_order`)
- `replace_geometry` / `replace_material` / `update_material`
- `update_camera` / `update_scene`
- `pause` / `resume` / `request_render` / `dispose`

Noop/redundant assignments to static tuples skip emission. In the browser, `main.js` invokes `ctrl.applyOps(ops, { immediateRender: true })` inside `flushPendingOps` (already inside `requestAnimationFrame`), rendering directly on the active frame instead of scheduling a second rAF.
