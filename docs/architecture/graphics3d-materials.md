# PyFront 3D Material System Architecture (H4.2)

## Overview
PyFront owns the public 3D material model in [materials.py](../../packages/python/pyfront/browser_runtime/client/graphics3d/materials.py) without exposing Three.js material classes to application developers. Three.js materials are instantiated and mutated incrementally on the main thread inside [graphics3d.js](../../packages/python/pyfront/browser_runtime/bridge/graphics3d.js).

## Supported Material Classes
- `Material` (`Material3D` alias): Common base with `id`, `name`, `color`, `opacity`, `transparent`, `alpha_test`, `depth_write`, `depth_test`, `side` (`"front"`, `"back"`, `"double"`), `double_sided`, `wireframe`, `visible`, `metadata`, reference counting, cloning, and disposal.
- `StandardMaterial`: Physically based metallic/roughness material supporting `roughness` `[0.0, 1.0]`, `metalness` `[0.0, 1.0]`, `emissive`, `emissive_intensity` `>= 0.0`, `flat_shading`, and texture slots (`map`, `normal_map`, `roughness_map`, `metalness_map`, `alpha_map`, `emissive_map`).
- `BasicMaterial`: Unlit flat/textured material (`map`, `alpha_map`) independent of scene lighting.
- `PhongMaterial`: Blinn-Phong diffuse/specular material (`specular`, `shininess >= 0.0`, `emissive`, `emissive_intensity`, `flat_shading`, `map`, `normal_map`, `alpha_map`, `emissive_map`).
- `NormalMaterial`: View-space surface normal debugger (`flat_shading`, `wireframe`, `opacity`, `side`, `depth_write`, `depth_test`).
- `LineBasicMaterial`: Polyline material (`color`, `opacity`, `transparent`, `depth_write`, `depth_test`, `linewidth`; WebGL drivers clamp `linewidth` to `1.0 px` on most desktop ANGLE/OpenGL/Metal backends).
- `PointsMaterial`: Point-cloud splats (`size > 0.0`, `size_attenuation`).

## Incremental Update, Sharing & Cloning
- Mutating properties (`mat.color = ...`, `mat.roughness = ...`) skips no-op writes and emits a single `{"op": "update_material", "material_id": ..., "props": ...}` message rather than rebuilding the material or scene.
- One `Material` instance shared across `N` meshes tracks `_ref_count` in Python and `materialRefs` in JS. Disposing one mesh decrements the count without freeing GPU resources needed by siblings.
- `mat.clone()` constructs a new `Material` with independent scalar/color properties while retaining shared references to underlying `Texture` instances.
