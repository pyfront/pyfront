# Phase H4.2 Validation Report — Materials, Textures, Lighting, Shadows & Environment

## 1. Delivered Subsystems

- **Materials ([materials.py](../../packages/python/pyfront/browser_runtime/client/graphics3d/materials.py)):** `Material` (`Material3D`), `StandardMaterial`, `BasicMaterial`, `PhongMaterial`, `NormalMaterial`, `LineBasicMaterial` (documents WebGL `1.0 px` line-width driver limit), and `PointsMaterial`. Full range/type validation, texture slots, incremental `update_material` sync preserving GPU material identity, ref-counted shared disposal, and independent `clone()`.
- **Textures ([textures.py](../../packages/python/pyfront/browser_runtime/client/graphics3d/textures.py)):** `Texture` (`Texture2D`), `DataTexture`, and `make_checker_texture` with color-space enforcement (rejects `"srgb"` on scalar data slots such as `normal_map`), external URI blocking (`http://`/`https://` rejected), binary `upload_texture` transfers, ref-counted disposal, and `Texture.from_file()` raising `NotImplementedError` for H4.5.
- **Lighting & Shadows ([lighting.py](../../packages/python/pyfront/browser_runtime/client/graphics3d/lighting.py)):** `AmbientLight`, `HemisphereLight`, `DirectionalLight`, `PointLight`, `SpotLight`, and opt-in `ShadowConfig` (`quality="low"|"medium"|"high"`, `map_size`, `bias`, `normal_bias`, `radius`, directional `camera_bounds`, `cast_shadow=False` and `receive_shadow=False` defaults).
- **Environment & Renderer ([environment.py](../../packages/python/pyfront/browser_runtime/client/graphics3d/environment.py), [core.py](../../packages/python/pyfront/browser_runtime/client/graphics3d/core.py), [graphics3d.js](../../packages/python/pyfront/browser_runtime/bridge/graphics3d.js)):** `Fog` (linear), `FogExp2`, `Scene.environment`, and `RendererConfig` (`tone_mapping`, `tone_mapping_exposure`, `output_color_space`, `shadows_enabled`, `shadow_type`) with non-recreating dynamic renderer updates.
- **Input Support & Reference Apps:** Native `range` and `color` inputs in [components.py](../../packages/python/pyfront/browser_runtime/client/components.py) & [main.js](../../packages/python/pyfront/browser_runtime/bridge/main.js); [examples/3d-material-lab/app.py](../../examples/3d-material-lab/app.py) and [examples/3d-lighting-studio/app.py](../../examples/3d-lighting-studio/app.py).

---

## 2. Verification & Honest Untested Gaps

- **H4.2 Unit & Chromium WebGL2 E2E ([test_h4_2_materials_lighting.py](../../tests/phase_h/test_h4_2_materials_lighting.py)):** Verified validation bounds, ref-counted shared material survival, cloning, color-space checks, targeted incremental ops, rendered WebGL non-background pixels, live PBR/Basic/Phong/Normal switching, checkerboard `DataTexture` toggle, shadow ON vs OFF pixel change, shadow quality resize (`512` / `1024` / `2048`), Directional/Point/Spot lighting, Linear/Exp2 Fog pixel change, ToneMapping, Background updates, zero console errors, and zero post-ready backend requests.
- **Clean Outside-Repo Wheel Check:** Rebuilt `dist/pyfront-0.1.0a0-py3-none-any.whl` and verified `examples/3d-lighting-studio/app.py` inside a clean outside-repository venv (`H4_2_CLEAN_WHEEL_PASSED=True`).
- **Remaining Untested Platforms & Future Scope:**
  - Safari/WebKit, macOS, physical mobile devices, Firefox/Edge runs of the new H4.2 scenes, and live online Pyodide package fetching remain unverified on this Windows 11 host.
  - Camera controls/OrthographicCamera (H4.3), raycast picking (H4.4), and GLTF/filesystem texture loading (H4.5) are intentionally deferred.
