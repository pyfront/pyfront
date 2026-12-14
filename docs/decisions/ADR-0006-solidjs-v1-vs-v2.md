# ADR-0006: SolidJS 1.9.x vs. SolidJS 2.0.x Selection for Phase 1

**Status:** Accepted (Phase 1)\
**Date:** 2026-12-12

## Context
During Phase 1 dependency validation on 2026-12-12, both SolidJS `1.9.20` (`v1-latest` dist-tag) and SolidJS `2.0.5` (`latest` dist-tag, initially released November 17, 2026) were available on npm. Because Solid 2.0 introduced major reactive graph changes and split web rendering into `@solidjs/web` + `@solidjs/vite-plugin`, we evaluated both tracks against stability, peer dependency maturity, Vite/Vitest/TypeScript compatibility, and upgrade isolation.

## Compatibility Data Observed (`npm view`, 2026-12-12)

| Dimension | SolidJS 1.9 Track | SolidJS 2.0 Track |
|---|---|---|
| Core package | `solid-js@1.9.20` (dist-tag `v1-latest`) | `solid-js@2.0.5` + `@solidjs/web@2.0.5` |
| Vite plugin | `vite-plugin-solid@2.11.17` | `@solidjs/vite-plugin@3.0.1` |
| Vite peer support | `vite: ^3..^9` (compatible with `vite@8.4.2`) | `vite: ^8.0.0 \|\| ^9.0.0` |
| Plugin dependency maturity | Uses mature `babel-preset-solid@^1.8.4` + `solid-refresh@^0.6.3`; zero pre-release peer deps | `peerDependencies` references `@solidjs/start-devtools: "^1.0.0-next.2"` (pre-release); released ~25 days prior (`2026-11-17`) |
| Reactive & DOM API stability | Battle-tested `createSignal`, `createMemo`, `createEffect`, `Dynamic`, `Show`, `For`, `ErrorBoundary`, `solid-js/web` `render` | Breaking package splits (`@solidjs/web`), altered `createEffect`/async graph semantics, strict untracked-read runtime changes |
| Node floor | Compatible with Node `v22.18.0` | `>=22.12.0` (compatible with Node `v22.18.0`) |

## Decision
Adopt **`solid-js@^1.9.20` + `vite-plugin-solid@^2.11.17`** alongside **`vite@^8.4.2`**, **`typescript@^5.9.3`**, **`vitest@^5.1.2`**, and **`happy-dom@^21.0.4`** for Phase 1.

*(Note: `happy-dom@21.0.4` is chosen over `jsdom@31.2.0` because `jsdom@31.2.0` declares `engines.node: "^22.22.2 || ^24.15.0 || >=26.0.0"`, whereas the local Node version is `v22.18.0`.)*

## Consequences
- **Zero Python-API Coupling:** SolidJS is strictly an internal implementation detail inside `packages/frontend/src/`. PyFront's Python API (`pf.signal`, `Element`, Wire Protocol `v: 1`) does not expose SolidJS types or APIs.
- **High Stability for Phase 1:** Avoids early 2.0 ecosystem churn and pre-release devtools peer references while delivering fine-grained reactivity, zero Virtual DOM, and Vite 8 ESM code splitting.
- **Clean Future Migration:** Upgrading `packages/frontend` from Solid 1.9.x to Solid 2.x in a future phase will remain completely non-breaking for PyFront users.

## Re-evaluation Trigger
Re-evaluate migrating `packages/frontend` to SolidJS 2.x after Solid 2.x ecosystems (devtools, testing-library, Vite plugin peers) drop `-next` pre-release references and stabilize across several minor releases.
