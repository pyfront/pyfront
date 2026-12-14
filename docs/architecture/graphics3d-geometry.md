# PyFront 3D Geometry & Binary Buffer Pipeline

**Status:** Implemented (Phase H4.1)\
**Primary Modules:** [geometry.py](../../packages/python/pyfront/browser_runtime/client/graphics3d/geometry.py), [graphics3d.js](../../packages/python/pyfront/browser_runtime/bridge/graphics3d.js)

---

## 1. Validated Primitive Geometries

All built-in constructors validate positive dimensions and minimum segment counts (`ValueError` on invalid arguments):

- `BoxGeometry(width=1.0, height=1.0, depth=1.0, width_segments=1, height_segments=1, depth_segments=1)`
- `SphereGeometry(radius=0.5, width_segments=24, height_segments=16, phi_start=0.0, phi_length=2*pi, theta_start=0.0, theta_length=pi)`
- `PlaneGeometry(width=1.0, height=1.0, width_segments=1, height_segments=1)`
- `CylinderGeometry(radius_top=0.5, radius_bottom=0.5, height=1.0, radial_segments=24, height_segments=1, open_ended=False)`
- `ConeGeometry(radius=0.5, height=1.0, radial_segments=24, height_segments=1, open_ended=False)`
- `TorusGeometry(radius=0.5, tube=0.2, radial_segments=16, tubular_segments=32, arc=2*pi)`
- `CapsuleGeometry(radius=0.35, length=0.8, cap_segments=8, radial_segments=16)`

---

## 2. Custom `BufferGeometry` & Zero-JSON Binary Transfer

Large vertex/index meshes **never** serialize float/index arrays into JSON specs:

1. `BufferAttribute` stores packed `array('f')` (`float32`), `array('I')` (`uint32`), or `array('H')` (`uint16`) data natively in Python memory.
2. `BufferGeometry.pack_binary()` packs all attributes (`position`, `normal`, `uv`, custom attributes) and optional `index` buffer into one contiguous binary `bytes` blob accompanied by a small byte-offset header.
3. On mount or dynamic `geometry.update_attribute(...)`, `View3D` sends the binary payload via `_TRANSPORT.notify_binary("view3d", "upload_geometry", ...)` which transfers an `ArrayBuffer` across the Web Worker boundary (`[ab]` transfer list) directly into `THREE.BufferGeometry` (`Float32Array` / `Uint32Array`) on the main thread.
4. `compute_bounding_box()` and `compute_bounding_sphere()` compute spatial bounds cleanly in Python (`BoundingBox3D`, `BoundingSphere3D`).
