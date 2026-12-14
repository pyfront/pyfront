# 2D Canvas, Native SVG & 3D Graphics Tutorials

All snippets match verified `0.1.0a0` Python modules.

## 1. Draw Interactive Shapes with Canvas (`pyfront.graphics`)

```python
import pyfront as pf
from pyfront.graphics import Canvas, Circle, Rect, TextShape

app = pf.App(title="Canvas Demo")

@app.page("/")
def home():
    clicks = pf.state(0)
    canvas = Canvas(width=600, height=320, background="#0f172a")
    canvas.add(Rect(x=40, y=50, width=180, height=110, fill="#8b5cf6", radius=12))
    canvas.add(
        Circle(
            x=320,
            y=160,
            radius=55,
            fill="#22c55e",
            on_click=lambda _ev: clicks.set(clicks.value + 1),
        )
    )
    canvas.add(TextShape(x=40, y=220, text=lambda: f"Circle clicks: {clicks.value}", fill="#e2e8f0"))
    return pf.Page(canvas.to_vnode())
```

Runnable showcase: [examples/canvas-drawing/app.py](../../examples/canvas-drawing/app.py).

## 2. Create Native Vector Graphics with SVG (`pyfront.svg`)

```python
import pyfront as pf
from pyfront.svg import SVG, SVGCircle, SVGGroup, SVGRect, SVGText

app = pf.App(title="SVG Demo")

@app.page("/")
def home():
    doc = SVG(width=500, height=260, view_box="0 0 500 260")
    doc.add(
        SVGGroup(
            SVGRect(x=20, y=20, width=460, height=220, rx=16, fill="#1e293b"),
            SVGCircle(cx=140, cy=130, r=55, fill="#38bdf8"),
            SVGText("PyFront Vector", x=230, y=138, fill="#f8fafc", font_size=24),
        )
    )
    return pf.Page(doc.to_vnode())
```

Runnable showcase: [examples/vector-editor/app.py](../../examples/vector-editor/app.py).

## 3. Build a Lit 3D Scene, Load a GLB Model & Animate (`pyfront.graphics3d`)

Before running 3D apps, ensure verified Three.js `0.187.0` assets are cached once locally:

```bash
pyfront runtime fetch --three
pyfront runtime verify --three
```

```python
import math
import pyfront as pf
from pyfront.graphics3d import (
    AmbientLight,
    Animation3D,
    AnimationClip3D,
    BoxGeometry,
    DirectionalLight,
    InstancedMesh,
    KeyframeTrack3D,
    Mesh,
    Model3D,
    OrbitControls,
    PerspectiveCamera,
    Scene,
    StandardMaterial,
    View3D,
    make_minimal_glb,
)

app = pf.App(title="3D Scene Tutorial")

@app.page("/")
def home():
    picked = pf.state("Click a 3D object")
    cube = Mesh(
        BoxGeometry(1.1, 1.1, 1.1),
        StandardMaterial(color="#8b5cf6", roughness=0.35, metalness=0.2),
        position=(-1.0, 0.7, 0.0),
        on_click=lambda ev: picked.set(f"Hit cube @ dist={ev.distance or 0:.2f}"),
    )
    # Load an in-memory .glb binary or a local file via Model3D.from_file("/assets/model.glb")
    glb_bytes = make_minimal_glb(base_color_rgba=(0.22, 0.74, 0.97, 1.0))
    model = Model3D.from_bytes(glb_bytes, position=(1.2, 0.7, 0.0))

    # Render 100 instanced cubes in a single GPU draw call
    grid = InstancedMesh(BoxGeometry(0.2, 0.1, 0.2), StandardMaterial(color="#ffffff"), count=100)
    for i in range(100):
        grid.set_transform_at(i, position=((i % 10) * 0.4 - 1.8, -0.1, (i // 10) * 0.4 - 2.0))
        grid.set_color_at(i, "#38bdf8" if i % 2 == 0 else "#6366f1")

    clip = AnimationClip3D(
        "Spin",
        [KeyframeTrack3D(cube, "rotation", [(0.0, (0, 0, 0)), (2.0, (0, math.tau, 0))])],
    )
    spin = Animation3D(clip, loop="repeat", auto_play=True)

    scene = Scene(AmbientLight(), DirectionalLight(position=(4, 7, 5)), cube, model, grid)
    cam = PerspectiveCamera(fov=45, position=(0, 2.5, 5.0), target=(0, 0.5, 0))
    view = View3D(scene=scene, camera=cam, controls=OrbitControls(), animations=[spin])
    return pf.Page(pf.Column(pf.Text(lambda: picked.value), view.to_vnode()))
```

Full 3D examples in this repo:
- [examples/3d-scene-graph/app.py](../../examples/3d-scene-graph/app.py)
- [examples/3d-material-lab/app.py](../../examples/3d-material-lab/app.py)
- [examples/3d-lighting-studio/app.py](../../examples/3d-lighting-studio/app.py)
- [examples/3d-interactive-playground/app.py](../../examples/3d-interactive-playground/app.py)
