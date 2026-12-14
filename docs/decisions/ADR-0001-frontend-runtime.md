# ADR-0001: Browser Runtime & Build Stack (TypeScript + SolidJS + Vite)

**Status:** Accepted (Phase 0)\
**Date:** 2026-12-12

## Context
PyFront requires a browser runtime capable of rendering dynamic component trees received from Python, executing fine-grained local state updates without server round trips, keeping initial JavaScript bundle size minimal, and remaining maintainable without building a custom DOM engine from scratch. Additionally, standard PyFront users must not need Node.js installed to run or deploy ordinary applications.

## Options Evaluated
1. **Custom Vanilla TypeScript DOM Engine**
   - *Pros:* Zero third-party framework dependency.
   - *Cons:* Reinvents reactive dependency tracking, reconciliation, keying, cleanup/disposal, and error boundaries — violating Principle 2.2 ("Do not reinvent existing technology unnecessarily").
2. **React + Vite**
   - *Pros:* Largest component ecosystem, familiar hooks model.
   - *Cons:* Virtual DOM diffing overhead, larger base runtime footprint (~40+ kB min+gzip for react + react-dom), and hook ordering rules complicate dynamic JSON-driven tree rendering.
3. **SolidJS + TypeScript + Vite (Prebuilt ESM Bundle)**
   - *Pros:* Fine-grained signal reactivity (`createSignal`, `createMemo`, `createEffect`) with no Virtual DOM, small runtime footprint, direct conceptual 1:1 alignment with PyFront's `pf.signal()` model, and clean dynamic component rendering (`Dynamic`, `For`, `Show`, `ErrorBoundary`). Vite produces tree-shaken ESM chunks enabling lazy loading of optional subsystems (e.g., Three.js, charts).
   - *Cons:* Smaller third-party widget ecosystem than React (mitigated by PyFront's built-in accessible component system and Phase 3 Web Component / custom TS extension adapter).

## Decision
Use **TypeScript + SolidJS** bundled with **Vite** into prebuilt static ESM assets packaged directly inside the Python distribution (`pyfront` wheel).

- **Framework contributors** use Node.js (v22+) and Vite inside `packages/frontend` to build the runtime bundle.
- **Standard PyFront users** consume the prebuilt bundle automatically from Python — **no Node.js installation required**.
- **Advanced extension authors** (Phase 3+) may optionally use Node/Vite to compile custom TypeScript frontend plugins.

## Consequences
- Every SolidJS signal maps directly to a PyFront `Signal` ID in the wire protocol.
- Optional heavy subsystems (Three.js 3D, charts, code editors) must be placed in separate dynamic `import()` chunks so core apps never pay their bundle cost.
- A measurable bundle-size budget (raw and gzip) will be recorded immediately after Phase 1 builds the first working bundle.

## Re-evaluation Trigger
Re-evaluate if SolidJS dynamic JSON-tree reconciliation proves awkward for Phase 3 custom extension interop or if a specific browser target breaks under SolidJS's reactivity primitives.
