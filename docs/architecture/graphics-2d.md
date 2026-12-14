# PyFront 2D Graphics Architecture (Phase H)

**Status:** Architecture Finalized (H0) -> H1–H5 Incremental Rollout ([ADR-0011](../decisions/ADR-0011-2d-graphics-architecture.md))

---

## 1. Subsystem Structure

```text
pyfront/browser_runtime/client/
├── graphics.py      # Public `pyfront.graphics` Canvas scene, layers, shapes, transforms, events
├── svg.py           # Public `pyfront.svg` retained SVG scene graph & native SVG DOM nodes
├── animation.py     # Declarative timelines, keyframes, easing & browser-scheduled playback (H3)
└── charts.py        # PyFront-owned scales, axes, legends & interactive charts (H4)
```

Also re-exported lazily as top-level attributes (`pf.Canvas`, `pf.SVG`, etc.) via PEP 562 in `pyfront.browser_runtime.client` and `pyfront` so non-graphics apps incur zero import cost.

## 2. Responsibility Contract

- **Owned by Python (Pyodide Worker):**
  - Declarative and imperative scene object models (`Canvas`, `Layer`, `Rect`, `Circle`, `Path`, `Text`, `SVG`, `Group`, etc.).
  - Reactive property evaluation via PyFront's `State`, `Computed`, and `Effect` engine.
  - Typed graphics event dispatch (`PointerEvent`, `WheelEvent`, `KeyEvent`), bounding-box / spatial-grid hit testing, selection, and undo/redo history.
  - Animation timeline definitions and chart scale/axis computation.
- **Executed Internally by Browser JS Bridge (`bridge/main.js` + modular helper):**
  - HiDPI (`window.devicePixelRatio`) canvas backing-store scaling & dirty-layer offscreen caching (`drawImage`).
  - Native `CanvasRenderingContext2D` drawing from compact binary/command buffers (`Float32Array` Transferables for bulk geometry).
  - Native `http://www.w3.org/2000/svg` DOM creation & incremental attribute/child patching.
  - `requestAnimationFrame` animation interpolation with zero per-frame Worker round trips.
  - Throttled/coalesced pointer & resize delegation with deterministic resource disposal (`dispose()` on component unmount).

## 3. UI Component Integration

- Every `Canvas` and `SVG` component inherits full `VNode` lifecycle integration via `Canvas.to_vnode()` / direct placement inside `pf.Page`, `pf.Column`, `pf.Card`, `pf.Show`, `pf.Router`, and `pf.ErrorBoundary`.
- Standalone helper `pf.display(graphic)` mounts directly inside `@app.page` or interactive scripts when a minimal canvas/SVG view is desired cleanly.
- All canvas backing stores, offscreen layer surfaces, `ImageBitmap` handles, animation RAF loops, and observers are cleaned up automatically when the owning PyFront component unmounts.
