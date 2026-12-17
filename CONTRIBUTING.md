# Contributing to PyFront

Thank you for helping improve PyFront (`0.1.0a2` Alpha candidate). Original PyFront code is licensed under **Apache License 2.0** ([LICENSE](LICENSE)); contributions submitted via pull requests are accepted under the terms of Apache License 2.0 (Section 5).

## Requirements

- **Python:** `>=3.11` (`3.11` and `3.14` verified on Windows; CI covers `3.11`–`3.14`)
- **uv:** Recommended Python package/environment manager
- **Node.js `20+` & npm:** Required **only** if modifying the archived legacy SolidJS bundle under `packages/frontend/`

## Local Development Setup

```bash
git clone https://github.com/pyfront/pyfront.git
cd pyfront
uv sync --locked
uv run pyfront runtime fetch
uv run pyfront runtime fetch --three
uv run playwright install chromium
```

If you need to rebuild or test the archived legacy frontend assets (`packages/frontend/`):

```bash
npm --prefix packages/frontend ci
npm --prefix packages/frontend run typecheck
npm --prefix packages/frontend test
npm --prefix packages/frontend run build
```

## Verification Before Opening a Pull Request

Run formatting, type checking, JS syntax checks, runtime checksum checks, and tests:

```bash
uv run ruff check packages tests examples
uv run pyright
uv run pyfront runtime verify --three
uv run pytest -v
```

*(Note: Networked Pyodide CDN tests marked `@pytest.mark.online` skip automatically unless `PYFRONT_RUN_ONLINE_PACKAGE_TEST=1` is set.)*

## Issues & Pull Request Workflow

1. **Report bugs or feature proposals** using the structured templates in `.github/ISSUE_TEMPLATE/` (`bug_report.yml`, `feature_request.yml`). Never report security vulnerabilities in public issues (see [SECURITY.md](SECURITY.md)).
2. **Fork and branch** from `main` with focused, well-tested changes.
3. **Complete the pull request checklist** in `.github/pull_request_template.md`, including tests for new behavior or bug fixes and updated docs where public APIs change.

## Architectural Rules for Contributors

1. **Public Python Ownership:** Developer-facing UI, reactivity, routing, 2D Canvas/SVG, and 3D `pyfront.graphics3d` APIs belong to PyFront Python modules—do not expose React, SolidJS, or raw Three.js objects as public application dependencies.
2. **Execution Boundaries:** Keep secrets, filesystem credentials, databases, and C-extension server code cleanly isolated on `@app.server` or server-only modules.
3. **Zero Per-Frame Worker IPC:** Continuous animations (`Animation`, `Animation3D`) and camera `OrbitControls` run on browser `requestAnimationFrame` with lifecycle/throttled events returning to Python.
4. **Offline & Verified Assets:** Never add hard runtime CDN dependencies without self-hosted SHA-256 verification, manifest locking, and upstream license review in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
