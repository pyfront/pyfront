# PyFront H3 Selection & Two-Stage Hit-Testing System

**Module:** [gfx_interaction.py](../../packages/python/pyfront/browser_runtime/client/gfx_interaction.py)

---

## 1. `SelectionManager` Public API

```python
import pyfront as pf

selection = pf.SelectionManager(surface)
selection.select(rect)
selection.add(circle)
selection.toggle(ellipse)
selection.select_all()
selection.select_in_rect(BBox(0, 0, 300, 200), mode="intersect")  # or mode="contain"
selection.clear()
```

### Capabilities
- **Reactive State:** `selection.selected_ids` (`State[tuple[str, ...]]`), `selection.selected_nodes`, `selection.selection_bounds()` (world-space union `BBox`), and `selection.subscribe(cb)`.
- **Automatic Exclusions:** Locked nodes (`node.locked=True`), nodes inside locked layers (`layer.locked=True`), and hidden nodes/layers (`visible=False` / `visibility="hidden"` / `display="none"`) cannot be selected individually, via `select_all()`, or via marquee `select_in_rect()`.

---

## 2. Hit Testing & Spatial Indexing

1. **Canvas Two-Stage Broad/Narrow Phase (`Layer.hit_test(..., skip_locked=True)`):**
   - Stage 1: Z-ordered cache (`_ordered_nodes`) + `64x64 px` Spatial Hash Grid (`_SPATIAL_THRESHOLD = 64` objects) indexes static shapes in reverse z-order, keeping dynamic/group objects in a small dynamic list.
   - Stage 2: Exact shape geometry (`contains_local_point`), with an axis-aligned fast path skipping `Transform` allocation and trigonometry when `rotation == 0`, `scale == 1`, `origin == 0`.
2. **SVG Hit Testing (`SVGNode.hit_test_point(..., skip_locked=True)`):**
   - Browser pointer clicks identify `[data-pf-svg-id]` natively in `O(1)`.
   - Python-side `SVGAdapter.hit_test` and `query_rect` invert local transforms and evaluate exact circle, ellipse, line distance, polygon/rect bounds, and parsed `<path d>` extents cleanly for unit tests, marquee selection, and snap alignment.
