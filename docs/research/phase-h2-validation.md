# Phase H2 Validation Report — Native SVG Graphics System (`pyfront.svg`)

## 1. Architecture Summary

- **Architecture Decision Record:** [ADR-0012](../decisions/ADR-0012-svg-architecture.md)
- **Design Specification:** [svg-graphics.md](../architecture/svg-graphics.md)
- **Implemented Modules:**
  - [packages/python/pyfront/svg.py](../../packages/python/pyfront/svg.py) — host-side import mirror matching the browser-side `pyfront.svg` public namespace
  - [packages/python/pyfront/browser_runtime/client/svg.py](../../packages/python/pyfront/browser_runtime/client/svg.py) — Python-owned SVG node model, `SVGTransform`, `Path` command builder/validator, `<defs>` resources (`LinearGradient`, `RadialGradient`, `Pattern`, `ClipPath`, `Mask`, `Filter`), reactive per-attribute / per-text / live child effect binding, typed `SVGEvent` bubbling (`stop_propagation()`), `to_svg()`, `SVG.from_svg()`, `export_svg()`, `export_png()`
  - [packages/python/pyfront/browser_runtime/client/svg_io.py](../../packages/python/pyfront/browser_runtime/client/svg_io.py) — Standalone SVG XML serializer & bounded strict security importer/sanitizer
  - [packages/python/pyfront/browser_runtime/bridge/svg.js](../../packages/python/pyfront/browser_runtime/bridge/svg.js) — Lazy-loaded native `http://www.w3.org/2000/svg` DOM builder, surgical patch applier (`svg_set_attr`, `svg_set_style`, `svg_set_text`, `svg_insert`, `svg_remove`), `getScreenCTM().inverse()` pointer coordinate mapper, `pointermove` throttling, and PNG raster export

---

## 2. Measured SVG Benchmarks in Real Chromium (`bench_h2_svg.py`)

Measured via [bench_h2_svg.py](../../experiments/graphics-2d/bench_h2_svg.py) using headless Chromium + self-hosted Pyodide `314.0.8` Worker (`performance.memory`, Playwright end-to-end click-to-DOM measurement; source JSON in [h2_svg_benchmark_results.json](../../experiments/graphics-2d/h2_svg_benchmark_results.json)):

| SVG Scene Scale | Total Mount Time (Page Nav -> DOM Ready) | Worker `appMountMs` | Surgical 100-Node Reactive Update | Preserved DOM Element Identity | JS Heap (MB) |
|---:|---:|---:|---:|:---:|---:|
| `100` `<rect>` nodes | `6386.92 ms` | `869.80 ms` | `74.98 ms` | Yes (`===`) | `9.54 MB` |
| `1,000` `<rect>` nodes | `6749.48 ms` | `905.90 ms` | `69.19 ms` | Yes (`===`) | `9.54 MB` |
| `10,000` `<rect>` nodes | `7826.48 ms` | `1952.00 ms` | `94.57 ms` | Yes (`===`) | `9.54 MB` |

### Key Conclusions & Comparison with H1 Canvas

- **Surgical Patch Scaling:** Because each reactive SVG attribute binds an independent `Effect` emitting `svg_set_attr` / `svg_set_text`, updating `100` nodes inside a `10,000`-element SVG scene completes in `94.57 ms` end-to-end without replacing untouched DOM nodes.
- **When to Prefer `Canvas` vs. `SVG`:** At `10,000` elements, initial DOM mounting adds ~`1.1 s` to `appMountMs` relative to `100` nodes (`1952 ms` vs. `869.8 ms`), whereas Phase H1 `Canvas` `BulkRects` transferred and rendered `10,000` rectangles in `7.90 ms` Python build / `95.42 ms` Chromium interaction latency. Use `pyfront.svg.SVG` for structured scenes (`<= ~2,500` interactive vector nodes, crisp zoomable UI, accessibility, SVG export) and `pyfront.graphics.Canvas` for `10,000+` bulk particles/heatmaps.

---

## 3. Cross-Browser & Clean-Wheel Verification

| Environment / Check | Target | Verified Result | Notes |
|---|---|---|---|
| Unit + Security + Chromium E2E ([test_h2_svg_foundation.py](../../tests/phase_h/test_h2_svg_foundation.py)) | Core primitives + E2E SVG app | **Passed** | Real `http://www.w3.org/2000/svg`, surgical attribute patching, bubbling/`stop_propagation`, `.svg`/`.png` export, 0 backend HTTP requests on local SVG interactions, clean unmount |
| Chromium Gallery E2E ([test_h2_cross_browser.py](../../tests/phase_h/test_h2_cross_browser.py)) | [examples/svg-gallery/app.py](../../examples/svg-gallery/app.py) | **Passed** | Responsive `viewBox`, reactive `<stop>` gradient color switching, rotation, `.svg` export |
| Microsoft Edge (`msedge`) | [examples/svg-design-studio/app.py](../../examples/svg-design-studio/app.py) | **Passed** | Real SVG DOM namespace, shape selection, rotation, live rect placement, `.svg`/`.png` export |
| Google Chrome (`chrome`) | [examples/svg-design-studio/app.py](../../examples/svg-design-studio/app.py) | **Passed** | Same full SVG Design Studio interactive suite |
| Mobile Chromium (`Pixel 7` emulation) | [examples/svg-design-studio/app.py](../../examples/svg-design-studio/app.py) | **Passed** | Touch viewport layout + SVG interactions |
| Headless Firefox (Marionette) | [examples/svg-design-studio/app.py](../../examples/svg-design-studio/app.py) | **Passed** | SVG namespace, `getBoundingClientRect` geometry, reactive rotation transform |
| Clean Outside-Repo Wheel (`dist/pyfront-0.1.0a0-py3-none-any.whl`) | Isolated temp venv (`--offline`) | **Passed** | Verified `svg.py`, `svg_io.py`, `svg.js` in wheel; `pyfront check`, `pyfront doctor`, `pyfront dev` + Chromium `.svg` export (`H2_CLEAN_WHEEL_PASSED=True`) |
| macOS / Safari WebKit / Physical Mobile | — | **Not tested** | No macOS/Safari host in current Windows environment |

---

## 4. Known SVG Security & Scope Boundaries

- Untrusted SVG XML imports (`SVG.from_svg`) enforce UTF-8 byte caps (`1 MiB` default), element count caps (`10,000` default), strict tag/attribute allowlists, and reject `<!DOCTYPE>`, `<!ENTITY>`, `<?xml-stylesheet`, `<script>`, `<foreignObject>`, inline `on*` event attributes, unsafe `javascript:`/`https:`/`//` image URLs, and unsafe CSS expressions.
- Advanced interactive editor workflows (selection marquee, resize/rotate gizmo handles, undo/redo stacks) and declarative SMIL/WAAPI/rAF animation timelines are scoped to Phase H3.
