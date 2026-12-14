# PyFront 3D Environment, Fog & Renderer Configuration (H4.2)

## Fog (`Fog` & `FogExp2`)
Defined in [environment.py](../../packages/python/pyfront/browser_runtime/client/graphics3d/environment.py):
- `Fog(color, near, far)`: Validates `0 <= near < far`; updates `scene.fog` incrementally when `color`, `near`, or `far` change.
- `FogExp2(color, density)`: Validates `density >= 0.0`; exponential-squared depth attenuation.
- Adding or removing `Scene.fog` triggers `markMaterialsNeedUpdate()` inside [graphics3d.js](../../packages/python/pyfront/browser_runtime/bridge/graphics3d.js) so active materials recompile fog shader flags.

## Renderer Configuration (`RendererConfig` & `View3D`)
- **Initialization-time settings:** `antialias`, `pixel_ratio_max`, `output_color_space` (`"srgb"` default or `"linear"`), `shadow_type` (`"pcf_soft"`, `"pcf"`, `"basic"`).
- **Dynamic runtime properties (never recreate `WebGLRenderer`):** `view.tone_mapping` (`"aces"`, `"neutral"`, `"reinhard"`, `"cineon"`, `"linear"`, `"none"`), `view.tone_mapping_exposure > 0`, and `view.shadows_enabled`.
- `Scene.background` and `Scene.environment` support dynamic updates, retaining/releasing any assigned environment `Texture`.
