# Phase H4.1 Performance Investigation & Large-Scene Benchmarks

**Environment:** Windows 11, CPython `3.14.9`, Pyodide `314.0.8` Web Worker, self-hosted Three.js `0.187.0`, Headless Chromium (`playwright 1.66.0`).\
**Benchmark Scripts:** [bench_h4_1_stage_profile.py](../../experiments/graphics-2d/bench_h4_1_stage_profile.py), [bench_h4_1_scenes.py](../../experiments/graphics-2d/bench_h4_1_scenes.py)\
**Raw Data:** [h4_1_stage_profile.json](../../experiments/graphics-2d/h4_1_stage_profile.json), [h4_1_scene_benchmarks.json](../../experiments/graphics-2d/h4_1_scene_benchmarks.json)

---

## 1. H4.0 `98 ms` Incremental Update Stage Breakdown

Profiling separated Python work, Worker dispatch, main-thread batching, Three.js mutation, and WebGL presentation:

1. **Python property + reactive Effect flush:** `0.011 ms` median (`0.022 ms` p95)
2. **Python JSON patch serialization:** `0.011 ms` median (`0.015 ms` p95)
3. **Worker DOM event -> Pyodide callback -> Main thread patch arrival:** `0.7 ms` median (`0.8 ms` p95)
4. **Baseline double-rAF bottleneck (`main.js` `flushPendingOps` -> second `requestRender()` rAF):** `46.25 ms` median (`47.8 ms` p95) in-page click-to-rendered (`54.21 ms` Playwright median).
5. **Optimization Applied:** When `applyOps(ops, { immediateRender: true })` runs inside `main.js` `flushPendingOps()` (already inside `requestAnimationFrame`), `graphics3d.js` executes `renderer.render(scene, camera)` immediately on that same display frame instead of deferring to a second rAF tick:
   - In-page click-to-rendered latency dropped from **`46.25 ms` -> `30.8 ms`** median (`32.1 ms` p95).
   - Main-thread JS `applyToRenderMs` (`objectMap` lookup + Three.js mutation + `renderer.render`) measured **`0.6 ms` median** (`0.8 ms` p95) for a 1-mesh scene (`1.3 ms` at 100 meshes, `2.1 ms` at 1,000 meshes, `9.2 ms` at 10,000 meshes).

---

## 2. Scale Benchmarks (`1` to `10,000` Meshes)

| Meshes | Py Construct | Py Serialize (`to_spec`) | Child Transform Emit | Parent Transform Emit | Worker `appMountMs` | WebGL Init | First Render | Child `applyToRenderJs` | JS Heap |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `1` | `0.274 ms` | `0.101 ms` | `0.005 ms` | `0.013 ms` | `300.9 ms` | `28.2 ms` | `33.4 ms` | `0.6 ms` (`0.8` p95) | `9.54 MB` |
| `100` | `2.481 ms` | `1.883 ms` | `0.005 ms` | `0.013 ms` | `345.7 ms` | `27.6 ms` | `35.4 ms` | `1.3 ms` (`1.7` p95) | `9.54 MB` |
| `1,000` | `22.662 ms` | `18.441 ms` | `0.005 ms` | `0.012 ms` | `464.3 ms` | `35.3 ms` | `43.5 ms` | `2.1 ms` (`2.2` p95) | `12.78 MB` |
| `10,000` | `221.946 ms` | `162.774 ms` | `0.005 ms` | `0.013 ms` | `1542.5 ms` | `82.4 ms` | `57.0 ms` | `9.2 ms` (`9.3` p95) | `37.77 MB` |

- Shared `BoxGeometry` kept `geometries_gpu = 2` across all scales up to `10,000` meshes (`1` shared `BoxGeometry` + `1` binary `BufferGeometry`).
- End-to-end Playwright binary `BufferGeometry` attribute upload (`btn-b` -> Pyodide -> `notify_binary` `ArrayBuffer` transfer -> WebGL render): `81.78 ms` (1 mesh), `81.54 ms` (100 meshes), `80.63 ms` (1,000 meshes), `115.21 ms` (10,000 meshes).
- Unmount GPU `dispose()` end-to-end: `72.02–82.98 ms` across all 4 scales.
