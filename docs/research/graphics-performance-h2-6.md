# Phase H2.6 Graphics Performance Profiling & Hardening Report

**Environment:** Windows 11, CPython `3.14.9`, self-hosted Pyodide `314.0.8` Web Worker, Headless Chromium (`playwright 1.66.0`).\
**Benchmark Script:** [bench_h2_6_profile.py](../../experiments/graphics-2d/bench_h2_6_profile.py)\
**Raw Data:** [h2_6_baseline_profile.json](../../experiments/graphics-2d/h2_6_baseline_profile.json) vs [h2_6_optimized_profile.json](../../experiments/graphics-2d/h2_6_optimized_profile.json)

---

## 1. Bottlenecks Diagnosed

1. **Canvas Linear Hit-Testing & Uncached Sorting (`graphics.py`):** Every `hit_test(x, y)` re-sorted `self.nodes` by `z_index` and computed `Transform.invert_point()` trigonometry over all shapes (`50.818 ms` p95 at `10,000` mixed Canvas shapes).
2. **SVG Unnecessary Per-Node `Scope` Allocation & Duplicate Registration Walk (`svg.py`):** Creating a child `Scope` for every static shape (`9,950` unused scopes at `10,000` elements) plus calling `_register_subtree` twice added Python bind/mount overhead (`1,591.9 ms` `appMountMs` at 10k).
3. **50,000-Rect `BulkRects` Re-Serialization (`graphics.py`):** Re-packing `250,000` float elements into a flat list inside `to_command()` cost `27.027 ms` in CPython per serialization.
4. **Canvas `Path2D` Re-Parsing (`canvas.js`) & Unfragmented SVG Child Append (`svg.js`):** Re-parsing SVG path strings per draw and appending thousands of DOM siblings without a `DocumentFragment`.

---

## 2. Implemented Optimizations

- **`graphics.py`:** Cached z-order sort (`_ordered_nodes`), axis-aligned fast path in `GraphicsNode.hit_test`, two-stage `64x64` Spatial Hash Grid (`Layer._SPATIAL_THRESHOLD = 64`), and cached `BulkRects._cached_flat`.
- **`svg.py`:** Lazy child `Scope` allocation (allocated only when reactive attributes or `text_content` exist) and `register=False` single-walk option in `to_dict()` from `_bind_reactive_to_scope()`.
- **`canvas.js` & `svg.js`:** Bounded `Path2D` cache (`512` entries) in `canvas.js`; `DocumentFragment` batched child insertion in `svg.js`.

---

## 3. Before vs. After Measurements

| Metric | Baseline (Before) | Optimized (After) | Change |
|---|---:|---:|---|
| Canvas 100 hit test (median / p95) | `1.132 ms` / `1.347 ms` | `0.149 ms` / `0.216 ms` | **7.6x faster** |
| Canvas 1,000 hit test (median / p95) | `9.744 ms` / `12.322 ms` | `0.258 ms` / `0.502 ms` | **37.8x faster** |
| Canvas 10,000 hit test (median / p95) | `14.711 ms` / `50.818 ms` | `0.215 ms` / `0.732 ms` | **69.4x faster p95** |
| Canvas 50,000 `BulkRects` serialize | `27.027 ms` | `0.027 ms` | Cached flat buffer |
| SVG 1,000 serialize (`to_dict`) | `14.066 ms` | `9.036 ms` | **1.56x faster** |
| SVG 10,000 construct + bind + mount (`appMountMs`) | `1591.9 ms` (`6999.9 ms` wall) | `1394.0 ms` (`6410.9 ms` wall) | **~200 ms saved in Worker** |
| Chromium incremental update latency (median across scales) | `~100 ms` (incl. Playwright IPC poll) | `~99.9–100.1 ms` | Stable `9.54 MB` JS heap |

Notice that Chromium `wall_to_first_frame_ms` is dominated (~`4.3–5.2 s` cold) by Pyodide Wasm initialization rather than scene complexity; non-graphics startup cost remains untouched because both bridges lazy-load.
