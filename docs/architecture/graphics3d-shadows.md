# PyFront 3D Shadow Architecture (H4.2)

## Opt-In Cost Model
Shadows are **disabled by default** on every `Object3D` (`cast_shadow=False`, `receive_shadow=False`) and every `Light` (`ShadowConfig(enabled=False)`) so scenes never incur accidental shadow-pass draw calls.

## Configuration & GPU Resource Management
- `ShadowConfig` supports presets via `quality`: `"low"` (`512x512`), `"medium"` (`1024x1024`), and `"high"` (`2048x2048`), custom `map_size` `[64, 8192]`, `bias`, `normal_bias`, `radius >= 0`, and directional orthographic `camera_bounds = (left, right, top, bottom, near, far)`.
- Changing `map_size` or `quality` at runtime updates the live light's shadow map size, disposes any previously allocated GPU `light.shadow.map` render target before setting it `null`, updates the light shadow camera projection matrix when directional, and triggers a single demand render.
- `RendererConfig.shadow_type` configures initialization shadow filtering (`"pcf_soft"` default, `"pcf"`, `"basic"`), while `View3D.shadows_enabled` dynamically toggles `renderer.shadowMap.enabled`.
