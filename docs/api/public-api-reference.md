# PyFront Public Python API Reference (`0.1.0a2` Source Candidate)

This reference documents verified public Python symbols in the current `0.1.0a2` source candidate. It has not been published; PyPI's latest version remains `pyfront-web==0.1.0a1`. All exports are implemented in `packages/python/pyfront/` without requiring React or SolidJS dependencies for normal user applications.

## 1. Core Application (`pyfront`)

- `App(title=..., theme=..., debug=False, allowed_origins=None, assets_dir=None, pyodide_dir=None, three_dir=None, snapshot_cache=True, ...)`
  - `background_start=True`: start Pyodide in the background after the application shell loads. Set false to require an explicit `window.__PYFRONT_RUNTIME__.ensureReady()` call.
  - `service_worker=True`: register the framework runtime Service Worker. Set false for applications that disable persistent runtime asset caching.
  - `@app.page("/")`: Registers a client-rendered page component (single-file extraction automatically preserves module imports and isolates client functions).
  - `@app.server` / `@app.server("name")`: Registers an explicit async or sync CPython backend RPC handler (offloaded cleanly if synchronous).
  - `@app.upload` / `@app.upload("name")`: Registers a multipart upload handler at `/_pyfront/upload`.
  - `.run(host="127.0.0.1", port=8000, reload=False)` & `.asgi_app` (Starlette ASGI 3 app).

## 2. Reactivity & Lifecycle (`pyfront`)

- **Signals & Computeds:** `state(initial)` (`State`), `computed(fn)` (`Computed`), `effect(fn)` (`Effect`), `Scope`
- **Lifecycle:** `on_mount(fn)`, `on_cleanup(fn)`
- **Context:** `create_context(default)`, `Provider(ctx, value=..., *children)`, `use_context(ctx)`
- **RPC & Server Events:** `await rpc(name, *args, **kwargs)`, `await rpc_stream(name, *args)`, `on_server_event(name, fn)`, `await load_package(name)`

## 3. Components, Routing & Forms (`pyfront`)

- **Layout & Structure:** `Page`, `Container`, `Card`, `Column`, `Row`, `Stack`, `Grid`, `Divider`
- **Typography & Display:** `Heading`, `Text`, `Badge`, `Alert`, `Spinner`, `Progress`, `Table`
- **Controls & Forms:** `Button`, `Input(type="text"|"email"|"password"|"number"|"search"|"url"|"range"|"color", min_value=..., max_value=..., step=...)`, `Textarea`, `Checkbox`, `Select`, `Switch`, `Form`, `FieldState`, `FormState`, `required`, `min_length`, `email_validator`
- **Navigation & Flow:** `Router`, `Route`, `RouteGroup`, `Outlet`, `Link`, `navigate`, `use_route`, `use_params`, `use_search_params`, `Show`, `For`, `Dynamic`, `ErrorBoundary`, `Navigation`, `Sidebar`, `Tabs`, `Modal`, `ToastContainer`, `push_toast`, `dismiss_toast`, `Transition`
- **Data Fetching & Styling:** `use_query`, `invalidate_query`, `clear_query_cache`, `Theme`, `StyleToken`, `@component`, `CustomElement`
- **Browser APIs:** `browser` (`clipboard`, `storage`, `history`, `focus`, `timers`, `observers`), `BrowserFile`

## 4. 2D Canvas & SVG Graphics (`pyfront.graphics`, `pyfront.svg`)

- **`pyfront.graphics`:** `Canvas`, `Rect`, `Circle`, `Ellipse`, `Line`, `Polygon`, `Polyline`, `Path`, `TextShape`, `ImageShape`, `Group`, `Layer`, `LinearGradient`, `RadialGradient`, `Matrix2D`, `ViewportTransform`, `SelectionManager`, `LayerManager`, `EditorController`, `HistoryManager`, `animate`, `Animation`
- **`pyfront.svg`:** `SVG`, `SVGGroup`, `SVGDefs`, `SVGLinearGradient`, `SVGRadialGradient`, `SVGPattern`, `SVGClipPath`, `SVGMask`, `SVGFilter`, `SVGRect`, `SVGCircle`, `SVGEllipse`, `SVGLine`, `SVGPolyline`, `SVGPolygon`, `SVGPath`, `SVGText`, `SVGTextSpan`, `parse_svg`, `serialize_svg`

## 5. 3D Graphics Engine (`pyfront.graphics3d`)

- **Scene Graph & Transforms:** `Scene` / `Scene3D`, `Object3D`, `Group`, `Mesh`, `Line`, `Points`, `InstancedMesh`, `AxesHelper`, `GridHelper`, `View3D`, `Vector3`, `Euler`, `Quaternion`, `Matrix4`
- **Geometries:** `BoxGeometry`, `SphereGeometry`, `PlaneGeometry`, `CylinderGeometry`, `ConeGeometry`, `TorusGeometry`, `CapsuleGeometry`, `BufferGeometry`, `BufferAttribute`, `BoundingBox3D`, `BoundingSphere3D`
- **Materials & Textures:** `Material`/`Material3D`, `StandardMaterial`, `BasicMaterial`, `PhongMaterial`, `NormalMaterial`, `LineBasicMaterial`, `PointsMaterial`, `Texture`/`Texture2D` (`from_file`, `from_bytes`), `DataTexture`, `make_checker_texture`
- **Lights, Shadows & Environment:** `AmbientLight`, `HemisphereLight`, `DirectionalLight`, `PointLight`, `SpotLight`, `ShadowConfig`, `Fog`, `FogExp2`, `RendererConfig`
- **Cameras, Controls, Picking, GLTF & Animation:** `PerspectiveCamera`, `OrthographicCamera`, `OrbitControls`, `TransformControls`, `Ray3`, `RayHit`, `PointerEvent3D`, `Selection3D`, `raycast_scene`, `Model3D` (`from_file`, `from_bytes`), `load_gltf`, `make_minimal_glb`, `KeyframeTrack3D`, `AnimationClip3D`, `Animation3D`
