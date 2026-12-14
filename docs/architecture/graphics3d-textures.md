# PyFront 3D Texture Architecture (H4.2)

## Scope
[textures.py](../../packages/python/pyfront/browser_runtime/client/graphics3d/textures.py) introduces Python-owned texture descriptors (`Texture`, `Texture2D`, `DataTexture`, and `make_checker_texture`) required by H4.2 materials, without pulling the H4.5 filesystem/GLTF asset loader forward.

## Color-Space & CSP Safety Rules
- **Color vs Data Maps:** Color/albedo (`map`, `emissive_map`) default to `"srgb"`. Scalar data slots (`normal_map`, `roughness_map`, `metalness_map`, `alpha_map`) reject `"srgb"` textures at assignment time to prevent accidental gamma decoding.
- **No External Network Requests:** `http://`, `https://`, `javascript:`, and `vbscript:` source URIs are rejected in both Python (`Texture(...)`) and JS (`graphics3d.js`). Supported inputs are local relative `/assets/...` URIs, `data:`/`blob:` URIs, and in-memory `DataTexture` RGBA buffers.
- **H4.5 Boundary:** `Texture.from_file(path)` raises `NotImplementedError` noting H4.5 asset loading.

## Binary `DataTexture` Pipeline & Disposal
- `DataTexture` validates exact `width * height * 4` RGBA byte length in Python and transfers raw `bytes` via `_TRANSPORT.notify_binary("view3d", "upload_texture", [view_id, tex.id, spec], raw)`.
- [main.js](../../packages/python/pyfront/browser_runtime/bridge/main.js) buffers early `upload_texture` transfers in `earlyView3DBinary` if dispatched during initial `View3D` mount before DOM attachment.
- `Material` retains and releases attached textures via `_ref_count`, freeing browser `THREE.Texture` instances only when the last referencing material releases them.
