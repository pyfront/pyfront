# Phase H4.2 Material, Lighting & Shadow Benchmarks

Measured with [bench_h4_2_materials.py](../../experiments/graphics-2d/bench_h4_2_materials.py) and recorded in [h4_2_material_benchmarks.json](../../experiments/graphics-2d/h4_2_material_benchmarks.json) (Windows 11, CPython 3.14.9 host + Pyodide 314.0.8 Worker + headless Chromium WebGL2).

## Python Material Construction, Serialization & Update Scaling
| Mode | Meshes | Construct (ms) | Serialize (ms) | Spec Size (KB) | Py Material Update Median (ms) |
|---|---:|---:|---:|---:|---:|
| Shared `StandardMaterial` | 1 | 0.44 | 0.167 | 1.55 | 0.004 |
| Shared `StandardMaterial` | 100 | 4.169 | 3.48 | 74.35 | 0.004 |
| Shared `StandardMaterial` | 1,000 | 37.913 | 37.816 | 741.83 | 0.002 |
| Shared `StandardMaterial` | 10,000 | 306.184 | 338.71 | 7421.45 | 0.004 |
| Separate `StandardMaterial` | 1 | 0.329 | 10.709 | 1.56 | 0.004 |
| Separate `StandardMaterial` | 100 | 5.71 | 3.297 | 75.19 | 0.004 |
| Separate `StandardMaterial` | 1,000 | 46.513 | 21.822 | 750.07 | 0.002 |
| Separate `StandardMaterial` | 10,000 | 395.49 | 312.592 | 7503.75 | 0.002 |

## Browser WebGL2 500-Mesh Shared Material, Multi-Light & Shadow Scenarios
- **Boot (500 shared meshes):** Three.js load `214.1 ms`, WebGL2 init `38.9 ms`, first render `47.8 ms`, GPU `materials=1`, `geometries=1`, initial JS heap `5.39 MB`.
- **20 Incremental Shared Material Updates:** Worker->DOM wall latency `110.165 ms` median (`130.394 ms` p95); main-thread JS material lookup + mutate `0.0 ms` median (`0.1 ms` p95); WebGL render `1.1 ms` median (`1.7 ms` p95).
- **Lighting & Shadow Presets (`renderExecMs`):**
  - Enabling multi-light (`PointLight` + `SpotLight`, first shader compile): `46.7 ms`
  - First shadow pass `512x512` (shadow shader compile): `46.1 ms`
  - Resize to `1024x1024`: `6.4 ms`
  - Resize to `2048x2048`: `3.2 ms`
  - Shadows disabled: `9.1 ms`
- **Post-Benchmark Resource State:** End JS heap `9.61 MB`, GPU `materials=1`, `geometries=1`, `textures=3` (no shader/material/geometry accumulation).
