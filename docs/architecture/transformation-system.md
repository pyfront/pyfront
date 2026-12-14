# PyFront H3 Coordinate Spaces & Transformation System

**Module:** [gfx_core.py](../../packages/python/pyfront/browser_runtime/client/gfx_core.py)

---

## 1. Coordinate Spaces Supported

1. **Local Coordinates:** Shape-intrinsic coordinates prior to node transform (`Rect(x, y, width, height)`, `Circle(cx, cy, r)`).
2. **Parent Coordinates:** Coordinates after applying the node's own `local_matrix()`.
3. **World Coordinates:** Composed hierarchy coordinates via `parent_world_matrix().multiply(local_matrix())`.
4. **Surface Coordinates:** Logical Canvas pixels (`0..width, 0..height`) or SVG `viewBox` user coordinates (`getScreenCTM().inverse()`).
5. **Screen / Client Coordinates:** DOM event `clientX, clientY` unprojected automatically by `canvas.js` (accounting for `devicePixelRatio` and CSS responsive scaling) and `svg.js` (`getScreenCTM().inverse()`).

---

## 2. `Matrix2D`, `BBox`, & `ViewportTransform`

- **`Matrix2D(a, b, c, d, e, f)`:** Immutable 2D affine matrix with `.translate()`, `.rotate(deg, cx, cy)`, `.scale()`, `.from_trs(...)`, `.multiply()`, `.determinant()`, `.inverse()`, `.apply_point()`, and `.invert_point()`.
- **`BBox(x, y, width, height)`:** Axis-aligned bounding box with `.contains_point()`, `.intersects()`, `.contains_box()`, `.transformed(matrix)`, and `.union_all(boxes)`.
- **`ViewportTransform(zoom, pan_x, pan_y)`:** Zoom-and-pan transform (`surface_to_world`, `world_to_surface`, cursor-anchored `zoom_at(factor, sx, sy)`). On Canvas, `set_viewport()` applies hardware canvas transforms without invalidating cached layers; on SVG, `set_view_box()` scales/pans via `viewBox` without mutating scene children.
- **Zoom-Invariant Overlay Handles:** Handle hit tolerance and overlay square sizes scale by `1.0 / viewport.zoom`.
