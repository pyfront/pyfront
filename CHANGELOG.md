# Changelog

All notable changes to PyFront are documented in this file.

## [0.1.0a1] — Alpha Release Preparation (Automatic Provisioning & UX Hardening)

> **Release Status:** Prepared at baseline commit `61e19c1` (plus `0.1.0a1` version/docs synchronization). Not yet published to TestPyPI or production PyPI.

### Highlights Since `0.1.0a0`
- **Phase K — Automatic Dependency Provisioning (`b307213`):**
  - Added the self-contained provisioning engine (`pyfront.provisioning`) with AST-based `Three.js` usage detection (`detect.py`), cross-process file locking (`locks.py`), atomic temporary staging/backup cache swaps (`assets.py`, `deps/cache.py`, `deps/resolver.py`), and read-only `[server].dependencies` diagnostics (`host.py`).
  - Added `pyfront setup` (`--all`, `--with-three`, `--project`, `--offline`, `--locked`, `--frozen`, `--force`, `--yes`, `--json`) and upgraded `pyfront dev` with automatic first-run provisioning plus `--offline`, `--no-auto-setup`, `--locked`, `--frozen`, `--with-three`, and `--yes`.
  - Upgraded `pyfront doctor` to read-only check runtime checksums, lockfile drift, host dependencies, and client/server boundaries cleanly without downloading or mutating project files.
  - Updated starter project templates (`pyfront.cli.templates`, targeting `pyfront-web>=0.1.0a1`) and onboarding guides to document automatic first-run provisioning and offline workflows.
  - Added the four transparent official PyFront PNG logos under `docs/assets/brand/` (strictly excluded from built `.whl` distributions).
- **Live Provisioning Gate & Brand Integration (`61e19c1`):**
  - Integrated the official PyFront repository banner (`docs/assets/brand/pyfront-repo-banner.png`) into `README.md`.
  - Verified live isolated-wheel provisioning against `registry.npmjs.org` (`pyodide==314.0.8`, `three==0.187.0`) and `cdn.jsdelivr.net` (`packaging==26.1`), warm-cache fast checks, offline zero-network behavior, and isolated ASGI `/_pyfront/health`.
  - Updated `test_brand_assets_copied_faithfully_and_excluded_from_wheel` to validate canonical `docs/assets/brand/` SHA-256 digests cleanly without requiring untracked local `pyfront_brand_assets/`.
- **Phase J & Version Synchronization (`0.1.0a1`):**
  - Builds on the J0–J1.2 canonical distribution identity (`pyfront-web`, `Apache-2.0`, hardened `.github/workflows/release.yml` OIDC Trusted Publishing with commit-SHA pinned `pypa/gh-action-pypi-publish`).
  - Synchronized package metadata (`pyproject.toml`, `uv.lock`, `pyfront.__version__`, templates, docs, and tests) to `0.1.0a1` to preserve clean TestPyPI/PyPI release parity after `0.1.0a0`.
  - **Outstanding External Actions:** Confirm TestPyPI `testpypi` and protected `pypi` GitHub Environments + Pending Trusted Publishers (`pyfront-web`), upload `docs/assets/brand/pyfront-repo-banner.png` as GitHub Social Preview, and manually dispatch `.github/workflows/release.yml`.

## [0.1.0a0] — Alpha Baseline (Pre-PyPI)

> **Release Status:** Source tree, wheel, and sdist build cleanly under **Apache License 2.0 (`Apache-2.0`)**. Not yet published to PyPI or TestPyPI.

### Highlights
- **Python-Native Browser Runtime:** Executes frontend UI logic in CPython compiled to WebAssembly (**Pyodide `314.0.8`**) inside a dedicated Web Worker paired with `Starlette` + `Uvicorn` backend RPC and IndexedDB `PF_SNAP_V1` warm snapshot caching.
- **Component & Reactive Engine:** Fine-grained Python `State`, `Computed`, `Effect`, `Scope` disposal, VDOM patching (`For`, `Show`, `Dynamic`, `ErrorBoundary`), `Form`/`FieldState`, `use_query`, and typed multi-page `Router` with persistent nested layouts.
- **Developer Tooling & Authoring:** Single-file `@app.page` + `@app.server` apps, modular `client/` projects, `pyfront.toml` + `pyfront.lock.json` client dependency locking, and CLI commands (`create`, `dev`, `check`, `deps`, `doctor`, `profile`, `info`, `runtime`).
- **Native 2D Graphics (`pyfront.graphics`, `pyfront.svg`):** Retained-mode binary-packed Canvas renderer, native SVG DOM engine with spatial hash indexing, shared `EditorController` / `HistoryManager` transform tools, and browser-rAF `Animation`.
- **Native 3D Graphics (`pyfront.graphics3d`):** Scene graph (`Scene`, `Object3D`, `Group`, `Mesh`, `Line`, `Points`), 3D math (`Vector3`, `Euler`, `Quaternion`, `Matrix4`), binary `BufferGeometry`, PBR `StandardMaterial`/`BasicMaterial`/`PhongMaterial`/`NormalMaterial`, procedural/binary `DataTexture` & file `Texture`, 5 light types + opt-in `ShadowConfig`, `Fog`/`FogExp2`, `RendererConfig`, `PerspectiveCamera`/`OrthographicCamera`, `OrbitControls`/`TransformControls`, `Ray3`/browser raycast picking, `Model3D` GLTF/GLB loader, native rAF `Animation3D`, and single-draw-call `InstancedMesh` backed by self-hosted Three.js `0.187.0` (`MIT`).
- **Packaging & Legal Hardening:** Adopted **Apache License 2.0** (`LICENSE`), completed third-party license audit ([THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md), [docs/release/license-audit.md](docs/release/license-audit.md)), bundled PEP 561 `py.typed`, explicit wheel + sdist rules, GitHub issue/PR templates, CI/release workflows, and full open-source documentation.
- **Release Audit & CI Verification (`2026-12-14`, `5fb58ed`):** Verified cross-platform GitHub Actions CI (`11/11` jobs across Ubuntu, Windows, macOS, Chromium E2E, packaging, and online Pyodide packages), completed live `pip-audit` (`0` CVEs across 27 runtime/dev packages) and `npm audit` (`0` vulnerabilities across 128 legacy entries), confirmed POSIX `uvloop==0.24.0` dual `Apache-2.0 OR MIT` licensing, and validated fresh `0.1.0a0` wheel/sdist isolated installs (`tests/packaging/test_wheel_and_sdist.py`).
- **Canonical Distribution Rename & Workflow Hardening (`2026-12-14`, J1.2):** Updated package-index distribution name to `pyfront-web` (`import pyfront` and CLI `pyfront` unchanged, `0.1.0a0` unchanged) to eliminate the TestPyPI `pyfront` (`DolphinDB`) conflict and `py-front` PyPI similarity risk, and hardened `.github/workflows/release.yml` with commit-SHA action pinning (`7245906fb61fa33a13554f9d5fb856fe61758086`, `v1.14.3`), `twine check --strict dist/*`, and SHA-256 logging. Publication awaits GitHub Environment + Trusted Publisher setup.
