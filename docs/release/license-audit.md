# PyFront (`0.1.0a0`) Software License & Dependency Audit

**Owner License Decision:** Original PyFront source code adopts **Apache License 2.0 (`Apache-2.0`)**.\
**Audit Method:** Inspected `pyproject.toml`, `uv.lock`, `.venv/Lib/site-packages/*.dist-info/METADATA` & `licenses/`, `packages/frontend/package.json` + `package-lock.json` + `node_modules/`, `.pyfront/runtime/`, `experiments/browser-python/node_modules/pyodide/package.json`, and repository asset trees (`packages/python/`, `examples/`, `docs/`). Upstream license URL verification against `https://www.apache.org/licenses/LICENSE-2.0.txt` was replaced by byte/line comparison against installed upstream Apache-2.0 license files (`packaging` `26.4` and `playwright` `1.66.0`) per local-only network rules.

---

## 1. Core Software, Bundled Assets & Runtime Inventory

| Component | Version | License | Source / Upstream | Distributed with PyFront? | Category | Required Action |
|---|---|---|---|---|---|---|
| **PyFront Original Code** | `0.1.0a0` | **Apache-2.0** | Original repository (`the repository root`) | **Yes** (`.whl` + `.tar.gz`) | Original code | Maintain root `LICENSE` (Apache-2.0) + PEP 639 `license = "Apache-2.0"` in `pyproject.toml`. |
| **Pyodide** | `314.0.8` | **MPL-2.0** (+ CPython `PSF-2.0`) | `registry.npmjs.org/pyodide` / `github.com/pyodide/pyodide` | **No** (fetched separately to `.pyfront/runtime/pyodide/314.0.8/` via `pyfront runtime fetch`) | Optional vendored/self-hosted runtime | Preserve upstream `package.json`/license files when mirroring; keep unmodified if relying on file-level MPL-2.0 boundary. |
| **Three.js (+ JSM Addons)** | `0.187.0` | **MIT** | `registry.npmjs.org/three` / `three.js authors` | **No** in `.whl`/`.tar.gz`; optional cached `.pyfront/runtime/three/0.187.0/` via `--three` | Optional vendored/self-hosted runtime | Preserve `LICENSE` (`Copyright © 2010-2026 three.js authors`) curated and SHA-256 verified alongside JS assets. |
| **SolidJS (`solid-js`)** | `1.9.20` | **MIT** (`Ryan Carniato`) | `npmjs.com/package/solid-js` | **Yes** — compiled bundle inside `packages/python/pyfront/assets/chunks/index-*.js` (bundled in `.whl` + `.tar.gz` for legacy `runtime="legacy"`) | Bundled legacy frontend asset | Include MIT copyright & permission text in `THIRD_PARTY_NOTICES.md` (included in `.whl` `.dist-info/licenses/` and `.tar.gz`). |
| **Media / Fonts / Icons / 3D Models** | — | None | `packages/python/`, `examples/`, `docs/` inspected (`0` `.png/.svg/.woff*/.glb/.wasm` files) | **No** third-party media files | Assets | Example geometry/shapes/GLB buffers are generated programmatically in Python. |

---

## 2. Python Dependencies (`pyproject.toml` & `uv.lock` — Runtime vs Dev)

### A. User-Installed Runtime Dependencies (`dependencies` + Transitives)

| Component | Version | License | Source / Copyright Verified Locally | Distributed with PyFront? | Required Action |
|---|---|---|---|---|---|
| **starlette** | `1.10.0` | **BSD-3-Clause** | PyPI (`Encode OSS Ltd`) | Installed by `pip`/`uv`, not vendored | Attribute in `THIRD_PARTY_NOTICES.md`. |
| **uvicorn** (`[standard]`) | `0.56.0` | **BSD-3-Clause** | PyPI (`Encode OSS Ltd`) | Installed by `pip`/`uv`, not vendored | Attribute in `THIRD_PARTY_NOTICES.md`. |
| **anyio** | `4.16.0` | **MIT** | PyPI (`Alex Grönholm`) | Runtime transitive (not vendored) | Permissive MIT; compatible with Apache-2.0. |
| **click** | `8.5.1` | **BSD-3-Clause** | PyPI (`Pallets`) | Runtime transitive (not vendored) | Permissive BSD-3-Clause. |
| **h11** | `0.16.0` | **MIT** | PyPI (`Nathaniel J. Smith`) | Runtime transitive (not vendored) | Permissive MIT. |
| **idna** | `3.22` | **BSD-3-Clause** | PyPI (`Kim Davies and contributors`) | Runtime transitive (not vendored) | Permissive BSD-3-Clause. |
| **typing-extensions** | `4.16.0` | **PSF-2.0** | PyPI (`PSF`) | Runtime transitive (not vendored) | Permissive PSF-2.0. |
| **colorama** *(Win only)* | `0.4.6` | **BSD-3-Clause** | PyPI (`Jonathan Hartley`) | Runtime transitive on Windows | Permissive BSD-3-Clause. |
| **httptools** | `0.9.0` | **MIT** | PyPI (`MagicStack Inc.`) | `uvicorn[standard]` extra (not vendored) | Permissive MIT. |
| **python-dotenv** | `1.2.4` | **BSD-3-Clause** | PyPI (`Saurabh Kumar` et al.) | `uvicorn[standard]` extra (not vendored) | Permissive BSD-3-Clause. |
| **PyYAML** | `6.0.4` | **MIT** | PyPI (`Ingy döt Net`, `Kirill Simonov`) | `uvicorn[standard]` extra (not vendored) | Permissive MIT. |
| **watchfiles** | `1.3.0` | **MIT** | PyPI (`Samuel Colvin`) | `uvicorn[standard]` extra (not vendored) | Permissive MIT. |
| **websockets** | `17.4` | **BSD-3-Clause** | PyPI (`Aymeric Augustin and contributors`) | `uvicorn[standard]` extra (not vendored) | Permissive BSD-3-Clause. |
| **uvloop** *(POSIX only)* | `0.24.0` (`uv.lock`) | **Apache-2.0 OR MIT** *(dual-licensed; `License: MIT License`, Apache-2.0 & MIT classifiers + `LICENSE-APACHE`/`LICENSE-MIT` in `.dist-info/licenses/`)* | PyPI `uvloop-0.24.0-cp314-cp314-manylinux2014_x86_64...whl` (`Copyright (C) 2016-present the uvloop authors and contributors`) | Runtime transitive on Linux/macOS (not vendored) | Verified in J0 (`2026-12-14`); permissive dual license compatible with `Apache-2.0`. |

### B. Build-Only & Development-Only Python Dependencies (`[build-system]`, `[dependency-groups] dev`)

| Component | Version | License | Source / Copyright Verified Locally | Distributed with PyFront? | Required Action |
|---|---|---|---|---|---|
| **hatchling** | `>=1.33.0` (cached build backend) | **MIT** | `pyproject.toml` `[build-system]` | **No** (build-time only) | Verify exact resolved version in CI build log. |
| **pytest** | `9.2.0` | **MIT** (`Holger Krekel and others`) | `.venv` `dist-info` | **No** (`dev` group only) | Excluded from `.whl` & runtime deps. |
| **httpx** | `0.29.0` | **BSD-3-Clause** (`Encode OSS Ltd`) | `.venv` `dist-info` | **No** (`dev` group only) | Excluded from `.whl` & runtime deps. |
| **httpcore** | `1.0.9` | **BSD-3-Clause** (`Encode OSS Ltd`) | `.venv` `dist-info` | **No** (dev transitive) | Excluded from `.whl`. |
| **certifi** | `2026.11.20` | **MPL-2.0** | `.venv` `dist-info/METADATA` | **No** (dev transitive via `httpx`) | Weak file-level copyleft on `certifi` only; never imported by or bundled in PyFront runtime. |
| **playwright** | `1.66.0` | **Apache-2.0** | `.venv` `dist-info` | **No** (`dev` group only) | Excluded from `.whl`. |
| **greenlet** | `3.5.6` | **MIT AND PSF-2.0** (`Armin Rigo` et al.) | `.venv` `dist-info` | **No** (dev transitive via `playwright`) | Excluded from `.whl`. |
| **ruff** | `0.17.7` | **MIT** (`Charles Marsh`, `Astral Software Inc.`) | `.venv` `dist-info` | **No** (`dev` group only) | Excluded from `.whl`. |
| **pyright** | `1.1.414` | **MIT** (`Robert Craigie`) | `.venv` `dist-info` | **No** (`dev` group only) | Excluded from `.whl`. |
| **nodeenv / pluggy / iniconfig / Pygments** | `1.12.0` / `1.7.0` / `2.3.1` / `2.21.0` | **BSD** / **MIT** / **MIT** / **BSD-2-Clause** | `.venv` `dist-info` | **No** (dev transitives) | Excluded from `.whl`. |

---

## 3. JavaScript Dependencies (`packages/frontend/`) — Archived Legacy Build Pipeline

`packages/frontend/node_modules/` is **never** included in `.whl` or `.tar.gz`. Only Vite's compiled output from `solid-js` (`1.9.20`) enters `packages/python/pyfront/assets/`.

| Component | Version | License | Category | Bundled Output? | Required Action |
|---|---|---|---|---|---|
| **solid-js** | `1.9.20` | **MIT** (`Ryan Carniato`) | Direct frontend dep (legacy `runtime="legacy"` fallback) | **Yes** (compiled into `assets/chunks/index-*.js`) | Preserve MIT license text & copyright in `THIRD_PARTY_NOTICES.md`. |
| **typescript** | `5.9.3` | **Apache-2.0** | Dev tooling only | **No** | Compatible; dev-only. |
| **vite** | `8.4.2` | **MIT** | Dev tooling only | **No** | Dev-only bundler. |
| **vite-plugin-solid** | `2.11.17` | **MIT** | Dev tooling only | **No** | Dev-only plugin. |
| **vitest** | `5.1.2` | **MIT** | Dev tooling only | **No** | Dev-only test runner. |
| **happy-dom** | `21.0.4` | **MIT** | Dev tooling only | **No** | Dev-only DOM mock. |
| **lightningcss** (+ 11 native platform packages) | `1.33.0` | **MPL-2.0** | Dev transitive via `vite` | **No** (CSS build tool only; not redistributed) | Highlighted per MPL-2.0 check; dev-only CSS minifier. |
| **caniuse-lite** | `1.0.30001832` | **CC-BY-4.0** | Dev transitive (`browserslist`) | **No** | Build-tool transitive only; not redistributed in wheel/sdist. |
| **baseline-browser-mapping / detect-libc / expect-type** | `2.11.44` / `2.1.2` / `1.4.0` | **Apache-2.0** | Dev transitives | **No** | Compatible; dev-only. |

---

## 4. Compatibility Summary

- **PyFront `Apache-2.0` Compatibility:** Cleanly compatible with all **BSD-3-Clause**, **BSD-2-Clause**, **MIT**, **ISC**, and **PSF-2.0** dependencies.
- **MPL-2.0 Components (`pyodide` runtime; dev-only `certifi` / `lightningcss`):** Compatible with an `Apache-2.0` project as separate unmodified files/packages (`Larger Work` under MPL-2.0 Section 3.3). PyFront must **not** strip upstream notices or relicense Pyodide files under Apache-2.0.
