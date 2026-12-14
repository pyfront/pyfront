# PyFront H3 Graphics Interaction Engine Architecture

**Status:** Implemented (Phase H3)\
**Primary Modules:**
- [gfx_core.py](../../packages/python/pyfront/browser_runtime/client/gfx_core.py) (`Matrix2D`, `BBox`, `ViewportTransform`, `GraphicsEvent`, `SceneAdapter`)
- [gfx_interaction.py](../../packages/python/pyfront/browser_runtime/client/gfx_interaction.py) (`CanvasAdapter`, `SVGAdapter`, `SelectionManager`, `LayerManager`, `EditorController`)
- [gfx_history.py](../../packages/python/pyfront/browser_runtime/client/gfx_history.py) (`HistoryManager`, `GeometryCommand`, `StyleCommand`, `CallbackCommand`, `CompositeCommand`)
- [animation.py](../../packages/python/pyfront/browser_runtime/client/animation.py) (`Animation`, `animate`)

---

## 1. Execution & Rendering Split

| Layer | Owner | Responsibilities |
|---|---|---|
| Python in Pyodide Worker | PyFront | Scene graphs, object identity (`id`, `parent`, `locked`, `z_index`), `Matrix2D`/`BBox` math, `SelectionManager`, `LayerManager`, `HistoryManager`, `EditorController` gesture state machine, `Animation` configuration |
| Minimal JS Bridges | [canvas.js](../../packages/python/pyfront/browser_runtime/bridge/canvas.js), [svg.js](../../packages/python/pyfront/browser_runtime/bridge/svg.js), [anim.js](../../packages/python/pyfront/browser_runtime/bridge/anim.js) | HiDPI Canvas draw, native `http://www.w3.org/2000/svg` DOM patching, pointer capture (`setPointerCapture` / `pointercancel`), rAF pointermove coalescing, browser `requestAnimationFrame` animation playback |

Canvas and SVG keep distinct rendering pipelines (`CanvasAdapter` vs `SVGAdapter`) while participating in unified selection, transform, layer, history, and animation APIs.

---

## 2. Input & Coalescing Pipeline

1. **Pointer Capture & Cancel:** Both `canvas.js` and `svg.js` call `setPointerCapture` on `pointerdown` and handle `pointercancel` cleanly (`releasePointerCapture` + `pointercancel` event to Python, restoring pre-drag geometry snapshots without corrupting history).
2. **rAF Coalescing:** Rapid `pointermove` events are coalesced via `requestAnimationFrame` alongside configurable `throttle_ms` (`16 ms` default), flushing pending moves deterministically before `pointerup` / `pointercancel`.
3. **Overlay Non-Interference:**
   - Canvas renders selection overlays on an isolated top `world_space=True, cache=False, locked=True` layer (`__pf_editor_overlay__`).
   - SVG renders selection boxes and guides with `pointer-events: none` and interactive transform handles (`nw/n/ne/e/se/s/sw/w/rotate`) with `data-pf-handle` so browser clicks target handles cleanly when visible and pass straight through elsewhere.
4. **Resource Cleanup:** `EditorController.dispose()` unsubscribes selection callbacks, disposes reactive `Effect` scopes, and clears overlay state.
