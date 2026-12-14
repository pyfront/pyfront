# ADR-0012: PyFront Native SVG Graphics Architecture

- **Status:** Accepted (Phase H2.0)
- **Date:** 2026-12-13
- **Authors:** PyFront Architecture & Graphics Engineering
- **Related:** [ownership-contract.md](../architecture/ownership-contract.md), [ADR-0011](ADR-0011-2d-graphics-architecture.md), [graphics-2d.md](../architecture/graphics-2d.md)

---

## Context

Phase H2 introduces a complete Python-native SVG subsystem (`pyfront.svg`) alongside PyFront's raster Canvas engine (`pyfront.graphics`). Empirical H0 benchmarks in Chromium showed that while Canvas binary batching excels at 10,000–50,000 non-DOM shapes, retained native SVG DOM excels at incremental updates (`0.7–1.9 ms` for 100 attribute edits inside a 10,000-element vector scene) while providing crisp resolution-independent rendering, native accessibility (`<title>`, `<desc>`, `role`, keyboard focus), and native browser vector hit-testing.

## Decision

1. **Separate Native Vector Backend (`pyfront.svg`):**
   - SVG uses genuine browser SVG DOM nodes (`document.createElementNS("http://www.w3.org/2000/svg", tag)`) rendered and updated by a dedicated lazy-loaded bridge module (`bridge/svg.js`).
   - SVG and Canvas stay cleanly separated in public APIs (`cx`/`cy`/`r`/`view_box` in SVG vs `x`/`y`/`radius` in Canvas) while sharing layout integration (`VNode`, `_Renderable`, `pf.display()`), PyFront's reactive `Scope`/`Effect` engine, and design tokens.

2. **Stable-Identity Surgical SVG DOM Patching:**
   - Python owns every `SVGNode` with a deterministic ID (`svg_1`, `svg_2`, ...).
   - Initial mount constructs SVG DOM trees and `<defs>` (gradients, patterns, clipPaths, masks, filters); subsequent reactive attribute updates emit surgical `svg_set_attr`, `svg_set_text`, `svg_insert`, and `svg_remove` patches without replacing the parent `<svg>` element or losing event listeners.

3. **Delegated Typed SVG Events:**
   - `bridge/svg.js` attaches delegated listeners on the root `<svg>` element and maps targets via `[data-pf-svg-id]` up ancestor groups to preserve bubbling and `stop_propagation()` with zero per-node `PyProxy` leaks.
   - Events normalize into Python `SVGEvent` instances with `target_id`, `client_x`, `client_y`, SVG user-space coordinates (`svg_x`, `svg_y` via `getScreenCTM().inverse()`), and modifier flags, with configurable `pointermove` throttling.

4. **Strict Security & Bounded Import/Export (`svg_io.py`):**
   - Export serializes clean UTF-8 standalone `<svg xmlns="http://www.w3.org/2000/svg">` strings (`to_svg()`) and browser downloads (`export_svg()` / raster `export_png()`).
   - Untrusted imported SVG (`import_svg()` / `SVG.from_svg()`) disables DTD/ENTITY declarations and enforces strict element and attribute allowlists, rejecting `<script>`, `<foreignObject>`, inline `on*` handlers, unsafe URLs, and unknown elements with explicit errors rather than silent script execution or geometry loss.

## Consequences

- Non-SVG PyFront apps pay zero startup cost (`svg.js` lazy-loads only on SVG mount; `pyfront.svg` lazy-loads via PEP 562).
- Developers choose Canvas for dense particle/pixel/freehand raster workloads and SVG for interactive vector diagrams, accessible charts, and vector editing without rewriting application logic.
