# PyFront Native SVG System (`pyfront.svg`)

**Status:** Phase H2.0 Design -> H2.1–H2.5 Implementation ([ADR-0012](../decisions/ADR-0012-svg-architecture.md))

---

## 1. Module Separation

```text
packages/python/pyfront/
├── svg.py                          # Public package mirror (`from pyfront.svg import ...`)
└── browser_runtime/
    ├── client/
    │   ├── svg.py                  # Core SVG nodes, Path builder, gradients/filters, events, reactivity
    │   └── svg_io.py               # Standalone SVG serializer & bounded XML security sanitizer/importer
    └── bridge/
        └── svg.js                  # Lazy-loaded SVG namespace DOM patcher, delegation, & PNG/SVG export
```

## 2. SVG vs. Canvas Selection Guide

| Criterion | Choose `pyfront.graphics.Canvas` | Choose `pyfront.svg.SVG` |
|---|---|---|
| Primary rendering | Raster 2D backing store (`devicePixelRatio`) | Native browser vector DOM (`http://www.w3.org/2000/svg`) |
| Best object count | `1,000–50,000+` bulk shapes/particles | `10–2,500` structured vector primitives & diagrams |
| Update pattern | Layer bitmap redraw / `BulkRects` batching | Surgical per-attribute / per-node DOM patching |
| Accessibility | Canvas fallback + keyboard focus | Native `<title>`, `<desc>`, `role`, `tabindex`, focusable nodes |
| Native export | Raster PNG (`export_png`) | Lossless vector SVG (`to_svg`, `export_svg`) + optional PNG |
