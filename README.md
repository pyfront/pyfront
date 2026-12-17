<p align="center">
  <img src="docs/assets/brand/pyfront-repo-banner.png" alt="PyFront - Python-native Frontend Framework" width="100%">
</p>

> **Project Status: Experimental Alpha (`0.1.0a2` local release candidate; not published)**\
> PyFront is under active early development (`Development Status :: 3 - Alpha`, licensed under **Apache License 2.0**). Public APIs may evolve before `1.0`. The latest published PyPI version remains `0.1.0a1`. Playwright WebKit was tested on Windows; native Safari/macOS and physical mobile hardware remain unverified.

**PyFront** is a Python-native full-stack frontend and graphics application framework where **Python executes frontend application logic in the browser** via WebAssembly (**Pyodide 314.0.8** inside a dedicated Web Worker), while the browser handles native DOM updates, styling, Canvas/SVG 2D graphics, and hardware-accelerated WebGL 3D rendering through a minimal internal JavaScript bridge.

Developers write normal Python components, reactive state, routers, forms, 2D drawings, and interactive 3D scenes—without requiring React, SolidJS, manual JavaScript wiring, or npm toolchains for user applications.

> Build modern interactive web applications using Python, including frontend logic that actually runs in the browser.

---

## How PyFront Differs

| Approach | Where UI Logic Executes | Ordinary Interaction Cost | Application Language |
|---|---|---|---|
| Server-driven Python UIs | Python backend on every event | Network/WebSocket round trip | Python |
| Transpiled/JS-wrapper frameworks | React/SolidJS compiled JS bundle | Browser JS execution | Python wrapper + Node/React build |
| **PyFront (Default Runtime)** | **Browser CPython WebAssembly (Web Worker)** | **No backend request for local UI state** | **Python** (+ explicit `@app.server` RPC) |

- **PyFront owns the framework:** Component model (`Page`, `Column`, `Row`, `For`, `Show`, `@component`), fine-grained reactivity (`state`, `computed`, `effect`), multipage routing (`Router`, nested `Outlet`, guards, lifecycle hooks `on_mount`/`ErrorBoundary`), `Form` validation, browser APIs (`storage`, `clipboard`, `upload`, observers), 2D Canvas (`pyfront.graphics`), native SVG (`pyfront.svg`), and 3D (`pyfront.graphics3d`) belong to PyFront's Python API.
- **Internal JS stays internal:** PyFront uses a small internal browser interoperability layer (`packages/python/pyfront/browser_runtime/bridge/` and Three.js `0.187.0` internally for WebGL2) for DOM patching, Worker startup, Canvas/SVG/WebGL rendering, and browser APIs. Ordinary PyFront application developers write Python, not JavaScript, React, or SolidJS.
- **Zero-CDN self-hosted runtime:** `pyfront dev` (and `pyfront setup`) automatically downloads, caches, and SHA-512/SHA-256 verifies pinned **Pyodide `314.0.8`**, declared browser packages, and optional **Three.js `0.187.0`** locally so apps run offline without external CDNs.

---

## Architecture Overview

```text
+-------------------------------------------------------------------+
| Browser Main Thread                                               |
|  - Immediate HTML/CSS shell render                                |
|  - Internal bridge/main.js: rAF DOM patcher & event delegation    |
|  - bridge/canvas.js & bridge/svg.js: native 2D Canvas & SVG DOM   |
|  - bridge/graphics3d.js: lazy-loaded Three.js 0.187.0 WebGL2      |
|  - IndexedDB PF_SNAP_V1 warm snapshot cache                       |
+---------------------------^---------------------------------------+
                            | Batched patches / binary ArrayBuffers
+---------------------------v---------------------------------------+
| Dedicated Web Worker (bridge/worker.js + Pyodide 314.0.8 Wasm)    |
|  - Runs developer client Python, @app.page routes, State/Effect   |
|  - AST-checked client boundary; zero direct OS/secret access      |
+---------------------------^---------------------------------------+
                            | Versioned JSON/Binary WebSocket RPC
+---------------------------v---------------------------------------+
| Backend CPython + Starlette + Uvicorn (server.py)                 |
|  - Serves verified Pyodide, Three.js, client bundle, & /assets/   |
|  - Executes @app.server handlers, DB/AI logic, & @app.upload      |
+-------------------------------------------------------------------+
```

---

## Installation & Quickstart

### Prerequisites
- **Python `>=3.11`** (`3.11` and `3.14` verified on Windows, Linux, and macOS CI for core suites; browser E2E tested on Chromium Windows/Ubuntu)
- A modern desktop browser with WebAssembly, Web Workers, and IndexedDB

### 1. Install PyFront

The published alpha is experimental and may change before `1.0`. PyPI currently serves `0.1.0a1`; `pip install` installs the latest published version, not this local `0.1.0a2` candidate:

```bash
python -m pip install pyfront-web
```

To work with the `0.1.0a2` source candidate:

```bash
git clone https://github.com/pyfront/pyfront.git
cd pyfront
uv sync --locked
```

### 2. Scaffold and Run Your First App

```bash
pyfront create my-app --template minimal
cd my-app
pyfront dev app:app
```

On the first `pyfront dev app:app` run, PyFront automatically checks `[server].dependencies`, prepares and SHA-256 verifies **Pyodide `314.0.8`**, resolves and caches any declared `[client].dependencies`, detects whether optional **Three.js `0.187.0`** is needed, and starts the server. Subsequent runs reuse verified shared caches in milliseconds.

To prepare resources explicitly ahead of time (for CI, Docker, or offline work):

```bash
pyfront setup
pyfront doctor
pyfront dev app:app --offline
```

> **Cache Locations:** By default, PyFront shares verified runtime and wheel caches across projects under `%LOCALAPPDATA%\pyfront\` on Windows and `${XDG_CACHE_HOME:-~/.cache}/pyfront/` on Linux/macOS. Pass `--project` to `pyfront setup` to store assets locally inside `.pyfront/` instead.

### Dependency Model

PyFront separates five distinct dependency classes rather than mixing browser and server environments:

1. **Host Python dependencies (`[server].dependencies` / `pyproject.toml`):** Managed by `uv` or `pip`. PyFront validates them read-only and never silently modifies your Python environment.
2. **Pyodide browser runtime (`314.0.8`):** Automatically downloaded, integrity-verified, and cached by `pyfront setup` and `pyfront dev`.
3. **Browser Python dependencies (`[client].dependencies`):** Resolved against the pinned Pyodide package catalog or local pure-Python wheels into `pyfront.lock.json` (arbitrary PyPI native extensions cannot run in WebAssembly).
4. **Three.js (`0.187.0`, optional):** Provisioned automatically when `[runtime].three = "auto"` and client AST detects `View3D` / `pyfront.graphics3d`, or when `[runtime].three = true` / `--with-three` is specified.
5. **Development tools (`pytest`, `playwright`, `ruff`, `pyright`):** Optional dev tooling outside automatic runtime provisioning.

### 3. Single-File Example (`app.py`)

```python
import pyfront as pf

app = pf.App(title="PyFront Counter")


@app.server
async def save_count(value: int) -> dict[str, int]:
    return {"saved": value}


@app.page("/")
def home():
    count = pf.state(0)
    saved = pf.state("Not saved")

    async def persist(_e=None):
        res = await pf.rpc("save_count", count.value)
        saved.set(f"Saved {res['saved']} on CPython server")

    return pf.Page(
        pf.Column(
            pf.Heading("PyFront Python-Native Counter"),
            pf.Text(lambda: f"Count: {count.value}"),
            pf.Button("Increment (Local)", on_click=lambda _e: count.set(count.value + 1)),
            pf.Button("Persist (Server RPC)", on_click=persist),
            pf.Text(lambda: saved.value),
        )
    )


if __name__ == "__main__":
    app.run()
```

Validate boundaries and run locally:

```bash
pyfront check app.py
pyfront dev app:app --reload
```

*(Note: `pyfront dev` expects a Python `module:attr` target such as `app:app`, whereas `pyfront check` accepts both `app.py` and `app:app`.)*

### Backend, ASGI, and WebSockets

`pf.App` is itself an ASGI application backed by Starlette. Use `app.run()` for local development, or serve `app.asgi_app` with an ASGI server such as Uvicorn. Functions registered with `@app.server` run on host CPython; browser code calls them with `await pf.rpc(...)` over PyFront's WebSocket RPC connection. Keep host-only dependencies, filesystem access, and secrets in server handlers rather than browser code.

### Runtime Configuration

The default runtime remains `pyodide`. Background startup and Service Worker asset caching are enabled by default and can be configured in Python:

```python
app = pf.App(
    runtime="pyodide",
    background_start=True,
    service_worker=True,
)
```

Or in `pyfront.toml`:

```toml
[runtime]
engine = "pyodide"
background_start = true
service_worker = true
```

Set `background_start = false` to wait for an explicit browser-side `window.__PYFRONT_RUNTIME__.ensureReady()` call. Set `service_worker = false` to disable framework runtime-asset caching; Python execution remains available. Cache Storage can preserve runtime files, but it does not persist the live Python interpreter or application state. The archived `runtime="legacy"` renderer remains available for compatibility and emits a deprecation warning.

---

## Core CLI Commands

| Command | Purpose |
|---|---|
| `pyfront create <name> [--template ...]` | Scaffold a starter project (`minimal`, `multipage`, `dashboard`, `ai`, `advanced`). |
| `pyfront setup [target] [--all] [--project] [--offline] [--locked\|--frozen]` | Pre-download and SHA-256 verify runtime assets and client dependencies cleanly. |
| `pyfront dev <module:app> [--reload] [--offline] [--no-auto-setup] [--locked\|--frozen] [--with-three]` | Provision missing project resources (unless disabled) and launch Uvicorn/Starlette. |
| `pyfront check <target>` | Run static AST client/server boundary verification & dependency checks. |
| `pyfront runtime [status\|fetch\|verify] [--three]` | Low-level inspection/fetch of self-hosted Pyodide `314.0.8` or Three.js `0.187.0`. |
| `pyfront deps [lock\|fetch\|check]` | Resolve `pyfront.toml` browser dependencies into `pyfront.lock.json` and local wheel cache. |
| `pyfront doctor` | Run read-only diagnostics on runtimes, manifests, lockfile drift, host deps, and readiness. |
| `pyfront profile <module:app>` | Measure cold/warm browser startup latency (when Playwright Chromium is installed). |
| `pyfront info` | Print PyFront version, Python path, and host OS details. |

---

## 2D & 3D Graphics Capabilities

- **Canvas 2D (`pyfront.graphics`):** Retained binary-packed `Canvas` with shapes (`Rect`, `Circle`, `Ellipse`, `Line`, `Polygon`, `Path`), gradients, shadows, transformations, spatial hit testing, freehand drawing, PNG export, and 60fps `animate()`. See [examples/canvas-drawing/app.py](examples/canvas-drawing/app.py).
- **Native SVG (`pyfront.svg`):** DOM-native vector scene graph (`SVG`, `SVGGroup`, shapes, `Path`, gradients, patterns, clip paths, masks, filters), `64x64` spatial hash hit testing, sanitized SVG import/export, PNG export, and H3 interactive vector tools (`EditorController`, `HistoryManager`, `SelectionManager`). See [examples/vector-editor/app.py](examples/vector-editor/app.py).
- **3D Engine (`pyfront.graphics3d`):** Lazy-loaded WebGL2 via self-hosted Three.js `0.187.0` (non-3D apps pay zero Three.js bytes):
  - `Scene`, `Object3D`, `Group`, `Mesh`, `Line`, `Points`, binary `BufferGeometry`, `InstancedMesh`
  - `StandardMaterial` (PBR), `BasicMaterial`, `PhongMaterial`, `NormalMaterial`, `Texture` / `DataTexture`
  - `AmbientLight`, `HemisphereLight`, `DirectionalLight`, `PointLight`, `SpotLight`, opt-in `ShadowConfig`, `Fog` / `FogExp2`, `RendererConfig` tone mapping
  - `PerspectiveCamera`, `OrthographicCamera`, `OrbitControls`, `TransformControls`, `Ray3` / `raycast_scene` / pointer events, `Model3D` (`load_gltf` / `make_minimal_glb`), and zero-IPC browser-rAF `Animation3D` timelines
  - Explore [examples/3d-scene-graph/app.py](examples/3d-scene-graph/app.py), [examples/3d-material-lab/app.py](examples/3d-material-lab/app.py), [examples/3d-lighting-studio/app.py](examples/3d-lighting-studio/app.py), and [examples/3d-interactive-playground/app.py](examples/3d-interactive-playground/app.py).

---

## Measured Performance & Known Trade-offs

Runtime-loading observations from one Windows 11 Playwright run are recorded in [CHANGELOG.md](CHANGELOG.md). They are environment-specific measurements, not guarantees. Resource Timing values and HTTP `Content-Length` are not measurements of actual wire-transfer bytes; actual cold network transfer size remains unmeasured. Earlier prototype measurements are retained as historical research in [docs/research/benchmarking-results.md](docs/research/benchmarking-results.md), [docs/research/h4-2-material-benchmarks.md](docs/research/h4-2-material-benchmarks.md), and [docs/research/h4-3-to-h4-6-validation.md](docs/research/h4-3-to-h4-6-validation.md).

- **Shell and runtime readiness are separate:** the HTML/CSS shell can render while Pyodide initializes in a Worker. First Python execution still waits for runtime readiness.
- **Local UI work runs in the browser:** local state changes do not require a backend request; explicit `@app.server` calls do.
- **3D Instancing (`InstancedMesh`):** `10,000` colored cubes plus an animated mesh rendered in `2` GPU draw calls in the measured test environment. Results depend on browser and graphics hardware.

---

## Current Limitations & Alpha Compatibility

- **Alpha Stability:** APIs across UI, 2D graphics, and 3D graphics are pre-1.0 (`0.1.0a2` candidate) and may change before `1.0`.
- **Browser & OS Support:** The runtime-loading Playwright tests passed on Chromium, Firefox, and WebKit on Windows 11. Earlier framework coverage also includes Windows Chrome/Edge, Firefox Marionette, and Pixel 7 mobile emulation; cross-platform core Python CI passed on Ubuntu, Windows, and macOS (`3.11`/`3.14`). **Native macOS Safari and physical iOS/Android devices remain unverified; Playwright WebKit on Windows is not a Safari/macOS certification.**
- **No Full HTML SSR/SSG Yet:** Initial routes serve a static loading shell (`_render_pyodide_shell`) before the Web Worker hydrates the DOM cleanly. Static marketing/SEO sites currently require an external static HTML shell ([docs/deployment/website-and-seo-readiness.md](docs/deployment/website-and-seo-readiness.md)).
- **Browser CPython Constraints:** Client code runs inside `wasm32-emscripten`; native server drivers (`psycopg`, local filesystems, sockets) belong strictly in `@app.server` handlers. WebGL `LineBasicMaterial.linewidth` is clamped to `1.0 px` by desktop browser drivers.

---

## Documentation Index

Start at **[docs/INDEX.md](docs/INDEX.md)** for tutorials, API reference, architecture contracts, ADRs, benchmarks, and release readiness reports.

---

## License & Contributing

- **License:** Original PyFront code is licensed under the **[Apache License 2.0](LICENSE)**. Third-party runtimes and bundled assets retain their own upstream licenses (such as Pyodide `MPL-2.0`, Three.js `MIT`, and legacy archived SolidJS `MIT` assets); see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and [docs/release/license-audit.md](docs/release/license-audit.md).
- **Contributing:** See [CONTRIBUTING.md](CONTRIBUTING.md) and [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).
- **Security:** See [SECURITY.md](SECURITY.md) before disclosing security issues.
- **Changelog:** See [CHANGELOG.md](CHANGELOG.md).
