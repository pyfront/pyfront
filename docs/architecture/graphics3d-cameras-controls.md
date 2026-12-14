# PyFront 3D Cameras & Interactive Controls (H4.3)

## Cameras ([cameras.py](../../packages/python/pyfront/browser_runtime/client/graphics3d/cameras.py))
- `PerspectiveCamera`: Validated `fov` `(0, 180)`, `0 < near < far`, positive `zoom`, `position`, `target`, `up`, `look_at()`, and bounding helpers `frame_bounds()` / `fit_object()` (using `BufferGeometry.get_bounding_box()`).
- `OrthographicCamera`: Parallel projection supporting explicit frustum bounds (`left < right`, `bottom < top`) or responsive `frustum_height` with `auto_aspect=True` adapting cleanly on container resize in [graphics3d.js](../../packages/python/pyfront/browser_runtime/bridge/graphics3d.js).
- Live swapping via `view.camera = next_cam` replaces the active camera and rebinds active controls without recreating `WebGLRenderer`.

## Controls ([controls.py](../../packages/python/pyfront/browser_runtime/client/graphics3d/controls.py))
- `OrbitControls`: Lazy-loads self-hosted Three.js `OrbitControls.js` inside browser `requestAnimationFrame` with zero per-frame Worker IPC. Bounded damping coast (`orbitDampFrames`) stops rendering cleanly once settled. Throttled `on_start` / `on_change` / `on_end` events synchronize Python camera target/position without fighting pointer drags.
- `TransformControls`: Lazy-loads Three.js `TransformControls.js` and adds `transformCtrl.getHelper()` cleanly to the scene graph. Supports `"translate"`, `"rotate"`, and `"scale"` modes, `"world"`/`"local"` space, snapping, automatic `OrbitControls` pause during gizmo drags, and silent Python transform sync (`_sync_transform_from_browser`).
