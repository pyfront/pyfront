# PyFront 3D Lighting Architecture (H4.2)

## Scene-Graph Integration
All lights live in [lighting.py](../../packages/python/pyfront/browser_runtime/client/graphics3d/lighting.py) and extend `Object3D`, participating in nested `Group` hierarchies, transforms (`position`, `visibility`), reparenting, disposal, and reactive bindings via `_bind_extra_reactive`.

## Supported Lights
- `AmbientLight(color, intensity)`: Uniform global illumination; `supports_shadow = False`.
- `HemisphereLight(sky_color, ground_color, intensity)`: Sky-to-ground ambient gradient; `supports_shadow = False`.
- `DirectionalLight(color, intensity, position, target, shadow)`: Sun-like parallel illumination with target aim point and optional orthographic `ShadowConfig`.
- `PointLight(color, intensity, distance, decay, position, shadow)`: Omnidirectional point source with physically accurate inverse-square default `decay = 2.0` (or `distance` falloff).
- `SpotLight(color, intensity, distance, angle, penumbra, decay, position, target, shadow)`: Cone light validating `0 < angle <= pi/2` and `0 <= penumbra <= 1`.

## Incremental Light Synchronization
- Mutations to `color`, `ground_color`, `intensity`, `target`, `angle`, `penumbra`, `distance`, `decay`, or `shadow` emit `{"op": "update_light", "object_id": ...}` without recreating the underlying Three.js light or target objects.
- `DirectionalLight` and `SpotLight` attach their internal `light.target` to the Three.js `Scene` automatically and detach/dispose shadow maps cleanly on object removal or viewport disposal.
