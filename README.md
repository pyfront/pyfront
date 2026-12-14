# PyFront

> **Project Status: Alpha (`0.1.0a0` — Not Yet Published on PyPI)**\
> PyFront is under active early development (`Development Status :: 3 - Alpha`, licensed under **Apache License 2.0**). Public APIs may evolve before `1.0`, PyPI distribution is not live yet (install locally from source or built distributions below), and macOS/Safari WebKit and physical mobile hardware remain untested.

**PyFront** is a Python-native full-stack frontend and graphics application framework where **Python executes frontend application logic in the browser** via WebAssembly (**Pyodide 314.0.8** inside a dedicated Web Worker), while the browser handles native DOM updates, styling, Canvas/SVG 2D graphics, and hardware-accelerated WebGL 3D rendering through a minimal internal JavaScript bridge.

Developers write normal Python components, reactive state, routers, forms, 2D drawings, and interactive 3D scenes—without requiring React, SolidJS, manual JavaScript wiring, or npm toolchains for user applications.

---

## How PyFront Differs

| Approach | Where UI Logic Executes | Ordinary Interaction Cost | Application Language |
|---|---|---|---|
| Server-driven Python UIs | Python backend on every event | Network/WebSocket round trip | Python |
| Transpiled/JS-wrapper frameworks | React/SolidJS compiled JS bundle | Browser JS execution | Python wrapper + Node/React build |
| **PyFront (Default Runtime)** | **Browser CPython WebAssembly (Web Worker)** | **0 backend requests** (`~16.7 ms` local click) | **Python** (+ explicit `@app.server` RPC) |

- **PyFront owns the framework:** Component model (`Page`, `Column`, `Row`, `For`, `Show`, `@component`), fine-grained reactivity (`state`, `computed`, `effect`), multipage routing (`Router`, nested `Outlet`, guards, lifecycle hooks `on_mount`/`ErrorBoundary`), `Form` validation, browser APIs (`storage`, `clipboard`, `upload`, observers), 2D Canvas (`pyfront.graphics`), native SVG (`pyfront.svg`), and 3D (`pyfront.graphics3d`) belong to PyFront's Python API.
- **Internal JS stays internal:** PyFront uses a small internal browser interoperability layer (`packages/python/pyfront/browser_runtime/bridge/` and Three.js `0.187.0` internally for WebGL2) for DOM patching, Worker startup, Canvas/SVG/WebGL rendering, and browser APIs. Ordinary PyFront application developers write Python, not JavaScript, React, or SolidJS.
- **Zero-CDN self-hosted runtime:** `pyfront runtime fetch` downloads and SHA-512/SHA-256 verifies pinned **Pyodide `314.0.8`** (and optional **Three.js `0.187.0`** with `--three`) locally so apps run offline without external CDNs.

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
- **Python `>=3.11`** (`3.11` and `3.14` tested on Windows 11)
- A modern desktop browser with WebAssembly, Web Workers, and IndexedDB

### 1. Install PyFront Locally and Fetch Self-Hosted Runtime Assets

*(PyFront `0.1.0a0` is not yet published on PyPI. Once published, install the canonical **`pyfront-web`** distribution via `pip install pyfront-web` / `uv pip install pyfront-web` while continuing to use `import pyfront` and the `pyfront` CLI. Currently, install from this source repository or a locally built `.whl` / `.tar.gz` archive.)*

```bash
git clone https://github.com/pyfront/pyfront.git
cd pyfront
uv sync --locked
pyfront runtime fetch
```

*(Optional for `pyfront.graphics3d` 3D scenes:)*

```bash
pyfront runtime fetch --three
pyfront runtime verify --three
pyfront doctor
```

> **Windows Note:** PowerShell/CMD users work identically with `python -m venv .venv` + `.venv\Scripts\activate` or `uv venv`. Runtime assets cache under `%LOCALAPPDATA%\pyfront\runtime\` on Windows and `~/.cache/pyfront/runtime/` on Linux/macOS (or `.pyfront/runtime/` with `--project`).

### 2. Scaffold and Run Your First App

```bash
pyfront create my-app --template minimal
cd my-app
pyfront check app:app
pyfront dev app:app
```

Open `http://127.0.0.1:8000` in your browser. `pyfront create` also supports `multipage`, `dashboard`, `ai`, and `advanced` templates.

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

---

## Core CLI Commands

| Command | Purpose |
|---|---|
| `pyfront create <name> [--template ...]` | Scaffold a starter project (`minimal`, `multipage`, `dashboard`, `ai`, `advanced`). |
| `pyfront dev <module:app> [--reload]` | Launch the Uvicorn/Starlette ASGI app with self-hosted runtime serving. |
| `pyfront check <target>` | Run static AST client/server boundary verification & dependency checks. |
| `pyfront runtime [status\|fetch\|verify] [--three]` | Download and SHA-256 verify self-hosted Pyodide `314.0.8` or Three.js `0.187.0`. |
| `pyfront deps [lock\|fetch\|check]` | Resolve `pyfront.toml` browser dependencies into `pyfront.lock.json` and local wheel cache. |
| `pyfront doctor` | Inspect runtime cache integrity, dependency locks, and app target readiness. |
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

Benchmarks below reflect single-environment measurements on Windows 11 (`CPython 3.14.9` host + Pyodide `314.0.8` + headless Chromium), not universal cross-hardware guarantees. See [docs/research/benchmarking-results.md](docs/research/benchmarking-results.md), [docs/research/h4-2-material-benchmarks.md](docs/research/h4-2-material-benchmarks.md), and [docs/research/h4-3-to-h4-6-validation.md](docs/research/h4-3-to-h4-6-validation.md).

- **Immediate HTML/CSS Shell:** `~48–65 ms` visible loading shell while Wasm boots in the background Worker.
- **Cold Interactive Startup:** `~4.9–5.8 seconds` (`~6.24 MB` compressed initial transfer) due to Pyodide WebAssembly download, instantiation, and CPython stdlib initialization. **PyFront is not suited where instant `<200 ms` SSR document interactivity on cold first paint is mandatory without pre-rendering.**
- **Warm Interactive Startup (`PF_SNAP_V1` IndexedDB Snapshot):** `~794–976 ms` (`~42–51 KB` wire transfer).
- **Local UI Latency:** `~16.7 ms` median (`0` backend HTTP/WS requests).
- **3D Instancing (`InstancedMesh`):** `10,000` colored cubes + an animated mesh render in `2` GPU draw calls with `0` post-ready network requests.

---

## Current Limitations & Alpha Compatibility

- **Alpha Stability:** APIs across UI, 2D graphics, and 3D graphics are pre-1.0 (`0.1.0a0`) and may change before `1.0`.
- **Browser & OS Support:** Verified primarily on Windows 11 (`Python 3.14.9`, plus offline unit subset on `Python 3.11.15`) using Headless Chromium, Windows Chrome, Windows Edge, headless Firefox Marionette, and Pixel 7 mobile emulation; core pure-Python tests passed under WSL2 Linux. **macOS, Safari/WebKit, and physical mobile devices have not yet been tested.**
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
