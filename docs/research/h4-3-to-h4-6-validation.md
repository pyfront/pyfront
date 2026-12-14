# Phase H4.3–H4.6 Validation & Benchmark Report

## 1. Delivered Milestones
- **H4.3 Cameras & Controls:** `PerspectiveCamera` enhancements (`fit_object`, `frame_bounds`, live `near`/`far`/`zoom`/`up`), `OrthographicCamera` with responsive `frustum_height`, lazy-loaded `OrbitControls` & `TransformControls`, and live `view.camera` switching.
- **H4.4 Raycast Picking & 3D Events:** Python `Ray3` / `raycast_scene` / `Selection3D` and browser main-thread `THREE.Raycaster` dispatching `PointerEvent3D` (`on_click`, `on_dblclick`, `on_pointer_down/up/move/enter/leave`, `View3D.on_pointer_miss`) with drag suppression and GLTF parent mapping.
- **H4.5 Asset Loading:** Traversal-safe `/assets/` & `/_pyfront/assets/` serving, `Texture.from_file`, `Texture.from_bytes`, `Model3D`, `load_gltf`, `Model3D.from_bytes`, embedded GLTF animation mixer playback, and pure-Python `make_minimal_glb`.
- **H4.6 3D Animation & Instancing:** Native browser rAF `KeyframeTrack3D`/`AnimationClip3D`/`Animation3D` (`loop="once"|"repeat"|"pingpong"`, `"linear"`, `"step"`, `"ease_in"`, `"ease_out"`, `"ease_in_out"`) with zero per-frame Worker IPC, and binary `InstancedMesh` rendering up to 10,000–50,000 instances.
- **Playground Showcase:** [examples/3d-interactive-playground/app.py](../../examples/3d-interactive-playground/app.py).

## 2. Measured H4.6 Instancing & Animation Benchmarks
Measured via [bench_h4_6_instancing_anim.py](../../experiments/graphics-2d/bench_h4_6_instancing_anim.py) ([h4_6_benchmarks.json](../../experiments/graphics-2d/h4_6_benchmarks.json)):

| Instances (`InstancedMesh`) | Construct (ms) | Binary Pack (ms) | Payload (KB) | Browser Draw Calls (w/ 1 Cube) | Post-Ready Net Reqs |
|---:|---:|---:|---:|---:|---:|
| 1 | 0.244 | 0.005 | 0.06 | — | — |
| 100 | 3.029 | 0.006 | 6.25 | — | — |
| 1,000 | 27.472 | 0.013 | 62.5 | 2 (`27` frames / 500ms) | 0 |
| 10,000 | 283.05 | 0.077 | 625.0 | 2 (`4` frames / 500ms, SwiftShader) | 0 |
| 50,000 | 1357.207 | 0.826 | 3125.0 | — | — |

## 3. Verification Summary & Honest Untested Gaps
- All 11 H4.2–H4.6 unit & real Chromium WebGL2 browser E2E tests passed ([test_h4_2_materials_lighting.py](../../tests/phase_h/test_h4_2_materials_lighting.py), [test_h4_3_to_h4_6_complete.py](../../tests/phase_h/test_h4_3_to_h4_6_complete.py)).
- Clean outside-repository wheel test verified on [examples/3d-interactive-playground/app.py](../../examples/3d-interactive-playground/app.py).
- **Untested Platforms & Scope Remaining:** Safari/WebKit, macOS, physical mobile devices, live online Pyodide package fetch, and dedicated Product Viewer / Game Scene showcase polish remain outside this Windows 11 test pass.
