# PyFront 3D Raycast Picking & Interaction Events (H4.4)

## Python Spatial & Selection Model ([events.py](../../packages/python/pyfront/browser_runtime/client/graphics3d/events.py))
- `Ray3(origin, direction)` with exact sphere (`intersect_sphere`) and slab AABB (`intersect_aabb`) intersections, plus `raycast_scene(scene, origin, direction)` honoring `visible` and `pickable` flags.
- `RayHit` & `PointerEvent3D` carry hit `object_id`, `object`, world `point`, world `normal`, `distance`, `uv`, `face_index`, `instance_id`, NDC coordinates, mouse button, and modifier keys.
- `Selection3D(multi=...)` provides reactive single/multi selection state (`selected_ids`).

## Browser Raycaster Integration ([core.py](../../packages/python/pyfront/browser_runtime/client/graphics3d/core.py), [graphics3d.js](../../packages/python/pyfront/browser_runtime/bridge/graphics3d.js))
- Pointer listeners (`pointerdown`, `pointerup`, `click`, `dblclick`, throttled `pointermove`, `pointerleave`) attach only when `View3D` is interactive.
- Drag guard (`distance > 6px`) prevents OrbitControls drags from misfiring `on_click`.
- `AxesHelper`, `GridHelper`, lights, and `TransformControls` gizmo helpers are excluded from scene picks unless explicitly configured (`pickable=True`).
- Multi-mesh `Model3D` GLTF nodes resolve via `pfRootOwnerId` back to their parent Python `Model3D` handler.
