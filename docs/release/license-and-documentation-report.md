# PyFront `0.1.0a0` — Final License Audit, Apache 2.0 Adoption & Open-Source Documentation Report

**Local Project:** `the repository root`\
**Target Remote Repository:** `https://github.com/pyfront/pyfront.git` (`https://github.com/pyfront`)\
**Release Target:** `0.1.0a0` (`Development Status :: 3 - Alpha`)

---

## 1. License Audit Summary

Full inventory recorded in [docs/release/license-audit.md](license-audit.md). Every inspected runtime, bundled asset, optional self-hosted runtime, and dev-only package in `the repository root` was checked against actual `.dist-info/METADATA` + `.dist-info/licenses/` files, `uv.lock`, `packages/frontend/package-lock.json`, `.pyfront/runtime/`, and `experiments/browser-python/node_modules/pyodide/package.json`.

- **Compatible Permissive Dependencies:** Starlette (`1.10.0`, `BSD-3-Clause`), Uvicorn (`0.56.0`, `BSD-3-Clause`), `anyio` (`MIT`), `click` (`BSD-3-Clause`), `h11` (`MIT`), `idna` (`BSD-3-Clause`), `typing-extensions` (`PSF-2.0`), `httptools` (`MIT`), `python-dotenv` (`BSD-3-Clause`), `PyYAML` (`MIT`), `watchfiles` (`MIT`), `websockets` (`BSD-3-Clause`), `colorama` (`BSD-3-Clause`), Three.js (`0.187.0`, `MIT`), and bundled legacy `solid-js` (`1.9.20`, `MIT`).
- **MPL-2.0 Components Identified:**
  - **Pyodide `314.0.8` (`MPL-2.0` + CPython `PSF-2.0`):** Optional self-hosted browser runtime fetched via `pyfront runtime fetch`, kept unmodified and excluded from PyFront's core wheel/sdist. Compatible with Apache 2.0 as unmodified separate runtime files under MPL-2.0 Section 3.3.
  - **`certifi` (`2026.11.20`, `MPL-2.0`) & `lightningcss` (`1.33.0`, `MPL-2.0`):** Dev-only transitive dependencies (`httpx` and `vite`, respectively); neither is imported by PyFront runtime nor redistributed in `.whl`/`.tar.gz`.
- **Unverified Locally (`NEEDS REVIEW`):** `uvloop` `0.24.0` (marker-gated POSIX extra on `uvicorn[standard]`, not installed in this Windows `.venv` and without license text inside `uv.lock`) -> verify on Linux CI.

---

## 2. Apache 2.0 Adoption Status — **DONE**

- Added canonical root [LICENSE](../../LICENSE) containing the verbatim official **Apache License, Version 2.0 (January 2004)** text (`TERMS AND CONDITIONS` Sections 1–9 + `APPENDIX`, using standard generic `[yyyy] [name of copyright owner]` placeholder without inventing any company or legal entity).
- Cross-checked Sections 1–9 line-by-line against installed upstream Apache-2.0 notices in `packaging-26.4` and `playwright-1.66.0` (`p1 == p2[:terms]: True`); live HTTPS verification against `https://www.apache.org/licenses/LICENSE-2.0.txt` was skipped (`NEEDS VERIFICATION`) under the local-only network rule.
- Updated [pyproject.toml](../../pyproject.toml) to PEP 639 `license = "Apache-2.0"` and `license-files = ["LICENSE", "THIRD_PARTY_NOTICES.md"]`, removed legacy `"License :: OSI Approved :: MIT License"` classifier, and included `"LICENSE"` inside `[tool.hatch.build.targets.sdist]`.
- Updated [docs/release/license-decision.md](license-decision.md) recording Apache 2.0 adoption.

---

## 3. Third-Party License Inventory — **DONE**

Updated [THIRD_PARTY_NOTICES.md](../../THIRD_PARTY_NOTICES.md) covering:
1. **Bundled wheel/sdist runtime asset:** Legacy `solid-js` `1.9.20` (`Copyright (c) 2016-2025 Ryan Carniato`, full `MIT` license text preserved because Vite minifies `packages/python/pyfront/assets/chunks/*.js`).
2. **Optional self-hosted runtimes (not inside core `.whl`/`.tar.gz`):** Pyodide `314.0.8` (`MPL-2.0`) and Three.js `0.187.0` (`Copyright © 2010-2026 three.js authors`, full `MIT` license text matching `.pyfront/runtime/three/0.187.0/LICENSE`).
3. **Mandatory Python runtime dependencies:** Starlette, Uvicorn, and verified permissive transitives with exact copyright holders from `.dist-info/licenses/`, plus explicit `NEEDS REVIEW` note for POSIX `uvloop`.

---

## 4. Files Created

- [LICENSE](../../LICENSE) (Apache License 2.0 full text)
- [docs/release/license-audit.md](license-audit.md)
- [docs/release/license-and-documentation-report.md](license-and-documentation-report.md) *(this report)*
- *(Created earlier in release-prep phase and retained/updated cleanly:)* `THIRD_PARTY_NOTICES.md`, `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, `SECURITY.md`, `CHANGELOG.md`, `README.md`, `.editorconfig`, `.gitattributes`, `.github/ISSUE_TEMPLATE/bug_report.yml`, `.github/ISSUE_TEMPLATE/feature_request.yml`, `.github/pull_request_template.md`, `.github/workflows/release.yml`, `packages/python/pyfront/py.typed`, `docs/INDEX.md`, `docs/api/public-api-reference.md`, `docs/graphics/2d-and-3d-tutorials.md`, `docs/guides/multipage-forms-and-components.md`, `docs/deployment/website-and-seo-readiness.md`, `docs/release/security-audit.md`, `docs/release/browser-compatibility.md`, `docs/release/release-readiness-audit.md`, `docs/release/release-readiness-report.md`, `tests/packaging/test_wheel_and_sdist.py`.

---

## 5. Files Modified (In Current License & Open-Source Pass)

- [pyproject.toml](../../pyproject.toml) (`license = "Apache-2.0"`, `license-files`, PEP `[project.urls]` matching `https://github.com/pyfront/pyfront`, `sdist` `"LICENSE"` inclusion, removed MIT classifier & unverified homepage URL)
- [THIRD_PARTY_NOTICES.md](../../THIRD_PARTY_NOTICES.md) (verbatim MIT notices for SolidJS & Three.js, verified runtime dep attribution table)
- [README.md](../../README.md) (Apache 2.0 adoption, explicit PyPI not-yet-published status, internal JS bridge distinction, routing/forms/lifecycle clarity, governance links)
- [CONTRIBUTING.md](../../CONTRIBUTING.md) (Apache 2.0 PR terms, Node 20+ legacy requirement note, test/lint commands, issue/PR workflow)
- [SECURITY.md](../../SECURITY.md) (honest clarification that GitHub Private Vulnerability Reporting is unverified until `pyfront/pyfront` is pushed)
- [CHANGELOG.md](../../CHANGELOG.md) (Apache 2.0 + pre-PyPI alpha baseline clarification)
- [docs/INDEX.md](../../docs/INDEX.md) (links to all onboarding, runtime, graphics, legal, security, and release docs; legacy notice note)
- [docs/architecture/overview.md](../architecture/overview.md) & [docs/architecture/component-model.md](../architecture/component-model.md) (added Phase 1 Historical Reference banners)
- [docs/release/license-decision.md](license-decision.md), [docs/release/release-readiness-audit.md](release-readiness-audit.md), [docs/release/release-readiness-report.md](release-readiness-report.md)
- [.github/workflows/ci.yml](../../.github/workflows/ci.yml) (ignored `tests/packaging` in non-browser matrix; added Playwright Chromium + self-hosted runtime setup to `packaging-wheel-and-sdist`)
- [.github/workflows/release.yml](../../.github/workflows/release.yml) (added Playwright Chromium + runtime setup prior to packaging verification test)
- [.github/pull_request_template.md](../../.github/pull_request_template.md) (Apache 2.0 contribution checklist item)
- [tests/packaging/test_wheel_and_sdist.py](../../tests/packaging/test_wheel_and_sdist.py) (added assertions verifying `LICENSE`, `THIRD_PARTY_NOTICES.md`, `License-Expression: Apache-2.0`, and `Project-URL: Repository`)
- Created [docs/architecture/development-status.md](../architecture/development-status.md) *(public technical summary; internal `AGENT_PROGRESS.md` excluded via `.gitignore`)*

---

## 6. Existing Documents Retained Intact

Preserved all core architecture contracts, guides, Phase B–H4 validation/benchmark reports, and ADRs (`ADR-0001` through `ADR-0013`), including [docs/architecture/ownership-contract.md](../architecture/ownership-contract.md), [docs/architecture/legacy-solidjs.md](../architecture/legacy-solidjs.md), [docs/protocol.md](../protocol.md), [docs/roadmap.md](../roadmap.md), and all `docs/research/*` reports.

---

## 7. Package Metadata Changes (`pyproject.toml`)

Verified emitted `.dist-info/METADATA` inside the built wheel:
- `Name: pyfront`, `Version: 0.1.0a0`, `Requires-Python >=3.11`
- `License-Expression: Apache-2.0`
- `License-File: LICENSE` & `License-File: THIRD_PARTY_NOTICES.md`
- `Project-URL: Repository, https://github.com/pyfront/pyfront`
- `Project-URL: Documentation, https://github.com/pyfront/pyfront/tree/main/docs`
- `Project-URL: Changelog, https://github.com/pyfront/pyfront/blob/main/CHANGELOG.md`
- `Project-URL: Issues, https://github.com/pyfront/pyfront/issues`
- `Development Status :: 3 - Alpha` classifier; runtime deps limited to `starlette>=1.10.0,<2.0` and `uvicorn[standard]>=0.56.0,<1.0`.

---

## 8. Wheel & Sdist Verification — **DONE**

Verified in `dist/` and inside isolated outside-repository `uv venv` installations ([tests/packaging/test_wheel_and_sdist.py](../../tests/packaging/test_wheel_and_sdist.py)):
- **Wheel (`pyfront-0.1.0a0-py3-none-any.whl`):** `289,728` bytes; contains `.dist-info/licenses/LICENSE`, `.dist-info/licenses/THIRD_PARTY_NOTICES.md`, `License-Expression: Apache-2.0`, `pyfront/py.typed`, Vite manifest & ESM chunks, all 7 `bridge/` JS/CSS files, `pyfront.graphics3d`, and excludes `.venv`, `.pyfront`, `node_modules`, `experiments`, `.env*`, `.pem`, `.key`.
- **Sdist (`pyfront-0.1.0a0.tar.gz`):** Tested at `477,996` bytes before final markdown report creation and rebuilt cleanly afterward; contains `pyproject.toml`, `LICENSE`, `THIRD_PARTY_NOTICES.md`, `README.md`, `docs/`, `packages/`, `examples/`, and `tests/`, excluding `.venv`, `.pyfront`, `node_modules`, `experiments`, `dist/`, and secrets.
- **Clean Installs:** Both `.whl` and `.tar.gz` install cleanly offline into isolated temp venvs outside `the repository root`, run `pyfront info`, `runtime verify --three`, `doctor --json`, `create minimal`, `check app:app`, and execute real Chromium WebGL2/SVG/Canvas/Worker apps.

---

## 9. Quality Check Results

| Check | Result | Notes |
|---|---|---|
| `uv run ruff check packages tests examples` | **DONE (`0` errors)** | `All checks passed!` (`experiments/` retains `147` pre-existing benchmark warnings excluded from package/CI scope). |
| `uv run pyright` | **DONE (`0` errors, `0` warnings, `0` infos)** | Full configured project pass. |
| `node --check` (`bridge/*.js`) | **DONE (`Passed`)** | All 6 bridge JS files checked. |
| `uv run pyfront runtime verify --three` | **DONE (`Passed`)** | `0.187.0` SHA-256 digests OK. |
| `npm --prefix packages/frontend run typecheck && test && build` | **DONE (`4 passed`)** | `tsc --noEmit`, `vitest run` (2 files / 4 tests), Vite production build (`706ms`). |
| `uv run pytest -v` | **DONE (`113 passed, 1 skipped`, `730.36s`)** | **1 skipped:** `test_g3_6_live_online_package_fetch_verify_browser_and_offline_reload` (`@pytest.mark.online`, skipped under local offline rule). |
| `uv run pytest tests/packaging/test_wheel_and_sdist.py -v` (post-final-doc rebuild) | **Re-verified** | Executed immediately after final `dist/` rebuild. |
| Markdown relative link & Python doc snippet checks | **DONE** | Zero broken relative links; all `README`/guide/tutorial Python blocks AST-parse cleanly. |

---

## 10. Unresolved Requirements & Outstanding Questions

| Item | Status | Notes / Required Action |
|---|---|---|
| Live verification against `https://www.apache.org/licenses/LICENSE-2.0.txt` | **NEEDS VERIFICATION** | Verified locally against upstream `packaging` + `playwright` `LICENSE` files; direct HTTPS fetch blocked under local-only rule. |
| POSIX-only `uvloop` `0.24.0` license metadata check | **NEEDS VERIFICATION** | Verify on `ubuntu-latest` CI runner (`uvloop` absent on Windows). |
| Live Pyodide CDN test (`pytest -m online`) | **BLOCKED** | Marked `@pytest.mark.online`; awaiting explicit network permission or remote CI dispatch. |
| Live PyPI `pyfront` availability check & Trusted Publishing | **BLOCKED** | Not queried locally (offline policy); configure PyPI/TestPyPI Trusted Publishers for `.github/workflows/release.yml`. |
| macOS / Safari WebKit & physical mobile verification | **NEEDS VERIFICATION** | Windows 11 host only (`Pixel 7` Chromium emulation tested). |
| Remote GitHub Actions CI run | **BLOCKED** | Blocked locally by no-push rule (`the repository root` has no `.git` yet). |

---

## 11. Git & Remote Status

- `git status` & `git remote -v` inspected: **`fatal: not a git repository`** (`Test-Path .git == False`).
- No local repository has been initialized, no `origin` remote is configured, and nothing has been committed or pushed.
- Target empty remote provided by owner: `https://github.com/pyfront/pyfront.git`.

---

## 12. Exact Safe Commands for Eventual First Git Initialization & Push

Run manually when ready to initialize Git and push `main` to GitHub (double-check `git status` before committing so only intended tracked files are staged):

```bash
cd the repository root
git init -b main
git status
git add .
git status
# Confirm .venv/, .pyfront/, dist/, node_modules/, and any .env files are ignored and NOT staged
git commit -m "chore: initial PyFront 0.1.0a0 alpha release under Apache-2.0"
git remote add origin https://github.com/pyfront/pyfront.git
git remote -v
git push -u origin main
```

*(Note: Enable GitHub **Private Vulnerability Reporting** under **Settings -> Code security and analysis** after the first push so [SECURITY.md](../../SECURITY.md) matches active repository settings.)*
