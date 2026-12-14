# PyFront 3D Transformation & Coordinate System Specification

**Status:** Implemented (Phase H4.1)\
**Primary Module:** [math3d.py](../../packages/python/pyfront/browser_runtime/client/graphics3d/math3d.py)

---

## 1. Coordinate & Angle Unit Conventions

- **Coordinate Space:** Right-handed 3D Cartesian system (`+X` right, `+Y` up, `+Z` toward viewer), matching WebGL and Three.js defaults.
- **Angle Units (Unambiguous):**
  - `Euler(x, y, z, order="XYZ")`, `Object3D.rotation`, and `PerspectiveCamera` internal orientations use **radians** by default.
  - Explicit degree APIs are named unambiguously: `Euler.from_degrees(x, y, z, order="XYZ")`, `euler.to_degrees()`, `Quaternion.from_euler_degrees(x, y, z)`, and `obj.rotation_degrees`.
- **Matrix Layout:** `Matrix4` stores 16 `float` elements in **column-major** order matching WebGL buffers and `THREE.Matrix4`.

---

## 2. Core Math Types

- **`Vector3(x, y, z)`:** Immutable vector supporting `+`, `-`, scalar `*` / `/`, `length()`, `length_sq()`, `normalize()`, `dot()`, `cross()`, `distance_to()`, `lerp()`, and `approx_eq()`.
- **`Euler(x, y, z, order="XYZ")`:** Validated rotation angles in `XYZ`, `YXZ`, `ZXY`, `ZYX`, `YZX`, or `XZY` order with `to_quaternion()` and `to_degrees()`.
- **`Quaternion(x, y, z, w)`:** Supports `identity()`, `normalize()`, `conjugate()`, `inverse()`, `multiply()` / `@`, `from_axis_angle()`, `from_euler()`, `from_euler_degrees()`, `to_euler()`, `transform_vector()`, and spherical interpolation `slerp()`.
- **`Matrix4`:** Supports `identity()`, `translation()`, `scaling()`, `rotation_quaternion()`, `rotation_euler()`, `compose(pos, quat, scale)`, `decompose()`, `multiply()` / `@`, `determinant()`, `inverse()`, `transform_point()`, and `transform_direction()`.

---

## 3. Local vs. World Transforms

- Each `Object3D` stores local `position`, `rotation` / `quaternion`, and `scale`.
- `obj.local_matrix()` computes `Matrix4.compose(position, quaternion, scale)`.
- `obj.world_matrix()` multiplies ancestor transforms recursively (`parent.world_matrix() @ local_matrix()`), evaluated on demand in Python when querying `world_position()`, `world_quaternion()`, `world_scale()`, `local_to_world()`, or `world_to_local()` — never recalculated per frame by Python during browser animation.
