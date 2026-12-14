# PyFront H3 Animation System (`pf.animate` / `Animation`)

**Python Module:** [animation.py](../../packages/python/pyfront/browser_runtime/client/animation.py)\
**Browser Engine:** [anim.js](../../packages/python/pyfront/browser_runtime/bridge/anim.js) (consumed by both [canvas.js](../../packages/python/pyfront/browser_runtime/bridge/canvas.js) and [svg.js](../../packages/python/pyfront/browser_runtime/bridge/svg.js))

---

## 1. API

```python
import pyfront as pf

anim = pf.animate(
    circle,
    duration=0.4,
    x=300,
    rotation=45,
    easing="ease_out",
    repeat=1,
    alternate=False,
)
anim.play()
```

### Supported Features
- **Properties:** `x`, `y`, `tx`, `ty`, `rotation`, `scale`, `scale_x`, `scale_y`, `opacity`, `fill`, `stroke` (hex & `rgb`/`rgba` color interpolation).
- **Easings:** `linear`, `ease_in`, `ease_out`, `ease_in_out`, `ease_out_back`.
- **Playback Controls:** `.play()`, `.pause()`, `.resume()`, `.cancel()`, `.interpolate_at(t)` (deterministic Python sampling), reactive `.status` (`idle | running | paused | finished | cancelled`), `on_complete` callback.
- **Accessibility:** Respects browser `(prefers-reduced-motion: reduce)` (`respect_reduced_motion=True` default) by jumping cleanly to final target properties.

---

## 2. Zero Per-Frame Worker Overhead

`.play()` dispatches a single control notification over `_TRANSPORT.notify("gfx_anim", "play", ...)` to `main.js`. The browser executes every frame inside `requestAnimationFrame` (`16.7 ms` median frame interval measured in Chromium) and sends only one final `finished` / `cancelled` notification back to Python to synchronize model state cleanly.
