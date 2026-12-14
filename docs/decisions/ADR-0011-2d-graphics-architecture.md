# ADR-0011: PyFront Native 2D Graphics Architecture (Canvas + SVG + Animation)

- **Status:** Accepted (Phase H0)
- **Date:** 2026-12-13
- **Authors:** PyFront Architecture & Graphics Engineering
- **Related:** [ownership-contract.md](../architecture/ownership-contract.md), [ADR-0007](ADR-0007-browser-python-runtime.md), [ADR-0009](ADR-0009-browser-interop.md)

---

## Context

Phase H introduces first-class Python-owned 2D Canvas, SVG, interactive editing, animation, and visualization capabilities without adding React, SolidJS, Three.js, or heavyweight third-party JS wrappers. Because PyFront application Python executes in Pyodide (`314.0.8`) inside a Web Worker, naive per-shape PyProxy FFI calls or per-frame Worker round trips create severe bottlenecks.

## Empirical Evidence ([H0 Prototype Benchmark](../../experiments/graphics-2d/bench_h0.py))

Measured in headless Chromium (`Windows 11`, Pyodide `314.0.8` Worker):

| Backend / Strategy | 100 Objects | 1,000 Objects | 10,000 Objects | 50,000 Objects | Incremental 100-Node Update |
|---|---:|---:|---:|---:|---:|
| **Pyodide FFI `OffscreenCanvas`** (`ctx.*` per shape) | — | `32.3 ms` | — | — | Requires per-shape PyProxy crossing |
| **Python Packed Binary Buffer -> Main-Thread Canvas 2D** | `5.9 ms` (`2.7` Py + `2.2` Draw) | `4.4 ms` (`3.5` Py + `0.6` Draw) | `20.3 ms` (`18.1` Py + `1.8` Draw) | `82.3 ms` (`70.1` Py + `11.8` Draw) | Compact dirty-layer / typed buffer redraw |
| **Native SVG DOM** (`createElementNS` + fragment) | `13.4 ms` (`3.7` Py + `8.9` DOM) | `23.5 ms` (`7.7` Py + `15.0` DOM) | `183.3 ms` (`58.8` Py + `117.6` DOM) | — | **`0.7–1.9 ms`** (`setAttribute` only) |
| **JS `requestAnimationFrame` track** (20 frames, 0 Py msgs/frame) | `15.99 ms` avg frame | — | — | — | Zero Worker/Python messaging overhead |

## Decision

1. **Zero-FFI Batched Canvas Rendering (Default Main-Thread `CanvasRenderingContext2D` + Dirty Layer Backing Store):**
   - Python owns `Canvas`, `CanvasScene`, `Layer`, shapes, transforms, gradients, hit-testing spatial indexes, and dirty flags.
   - Python compiles dirty layers into compact typed/binary draw buffers (`Float32Array` fast path for bulk primitives) + structured op arrays sent once per flush over `postMessage` (Transferable `ArrayBuffer` when binary).
   - Main-thread JS renders onto a HiDPI-scaled (`devicePixelRatio`) `<canvas>` with offscreen `<canvas>` per-layer caching so clean layers blit via a single `drawImage`.
   - We explicitly rejected direct Pyodide->`OffscreenCanvas` FFI because even 1,000 shapes took `32.3 ms` (7.3× slower than binary batching) and `transferControlToOffscreen()` blocks CSS font/theme token resolution and flexible DOM resizing.

2. **Native SVG DOM with Targeted Attribute/Child Patching:**
   - Python owns `SVG` (`pyfront.svg`), shapes, paths, groups, gradients, clipPaths, masks, filters, viewBox, and reactive props.
   - Browser JS maintains retained `SVGElement` nodes keyed by node ID and applies surgical `svg_set_attr`, `svg_insert`, and `svg_remove` patches (`0.7–1.9 ms` for 100 updates inside a 10,000-node scene) rather than rebuilding trees or rasterizing vector art.

3. **Declarative Browser-Scheduled Animation Engine:**
   - Python defines animation timelines, properties, durations, easings, delays, loop counts, and `prefers-reduced-motion` policy; JS interpolates tracks inside `requestAnimationFrame` at display refresh rate with **zero per-frame Python Worker messages**.

4. **Lazy Startup Isolation:**
   - `pyfront.graphics`, `pyfront.svg`, and `pyfront.charts` are exposed via PEP 562 lazy loading in `pyfront/__init__.py` so non-graphics apps pay zero startup or bundle overhead.

## Consequences

- Ordinary apps keep fast startup unchanged.
- Both Canvas (`>50k` primitives) and SVG (`>10k` retained interactive DOM nodes) play to their browser strengths behind coherent Python-native APIs.
- Pointer movement events support explicit throttling/coalescing modes so high-frequency pointer moves do not flood the Pyodide Worker unless requested.
