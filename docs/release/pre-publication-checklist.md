# PyFront `0.1.0a0` — Final Pre-Publication Git & CI Checklist (Curated Commit Candidate)

**Target Remote:** `https://github.com/pyfront/pyfront.git`\
**Local Git State:** Not initialized (`Test-Path .git == False`; `git status` -> `fatal: not a git repository`)\
**Audit Policy Note:** Strict local-only checks were performed with **zero** network/API requests, commits, pushes, or git initialization.

---

## 1. Pre-Publication Audit Checklist

| # | Requirement | Status | Evidence & Technical Verification | Next / Required Action |
|---|---|---|---|---|
| 1 | **`.gitignore` coverage & intentional sample exclusions** (`.venv/`, `.pyfront/`, `dist/`, `node_modules/`, `.env`, `!.env.example`, Playwright caches, temp files, curated exclusions) | **DONE** | Updated [.gitignore](../../.gitignore): globally ignores `node_modules/`, `.venv/`, `.pyfront/`, `dist/`, `packages/frontend/dist/`, `packages/python/pyfront/assets/`, `.playwright/`, `ms-playwright/`, `playwright-report/`, `test-results/`, `blob-report/`, `*.secret`, `*credentials*.json`, `*.p12`, `*.pfx`, `*.log`, `*.tmp`, `*.bak`, `.DS_Store`, `Thumbs.db`, `.env`, `.env.*` while preserving `!.env.example`. Explicitly excluded `deep-research-report (3).md`, `experiments/browser-python/transcrypt/__target__/`, `experiments/browser-python/transcrypt/.venv/`, and `AGENT_PROGRESS.md`. Verified `is_ignored(".env") == True`, `is_ignored(".env.local") == True`, and `is_ignored(".env.example") == False`. | Inspect `git status` after manual `git init` & before `git add .`. |
| 2 | **Fresh-checkout CI rebuild of `packages/python/pyfront/assets/`** | **DONE** | Tested from an isolated temporary directory containing only the curated `287` commit files (no `assets/`, `node_modules/`, `.venv/`, or `.pyfront/`): `npm --prefix packages/frontend ci --offline && npm run build` regenerated `assets/.vite/manifest.json` + chunks, and `uv build --wheel --sdist --offline` built `.whl` + `.tar.gz` cleanly. Also verified [asgi.py](../../packages/python/pyfront/server/asgi.py#L62-L78) handles absent `assets/` gracefully in `python-core-matrix`. | None locally. |
| 3 | **Secret, binary, local-path & large-file scan on curated candidates** | **DONE** | Scanned all `287` curated files (`2,360,637` B total): `0` private key blocks, `0` secret tokens, `0` binary blobs, `0` broken markdown links, and `0` local drive path (`D:\`/`C:\`) leaks across public docs. Largest legitimate files are `uv.lock` (`173,929` B), `graphics3d.js` (`88,097` B), `gfx_interaction.py` (`74,623` B), `package-lock.json` (`68,547` B), and `core.py` (`64,038` B). | Ready to stage as-is. |
| 4 | **Root Apache 2.0 `LICENSE` & `THIRD_PARTY_NOTICES.md`** | **DONE** *(live URL check `NEEDS VERIFICATION`)* | Verified root [LICENSE](../../LICENSE) (`11,357` B, verbatim Apache 2.0 text matched against local `packaging-26.4` + `playwright-1.66.0` upstream files) and [THIRD_PARTY_NOTICES.md](../../THIRD_PARTY_NOTICES.md) (`6,353` B) are included in the curated commit and `.whl`/`.tar.gz`. Direct HTTPS fetch to `apache.org/licenses/LICENSE-2.0.txt` skipped under offline policy. | Optionally verify `LICENSE` against live upstream URL once networked. |
| 5 | **GitHub Actions CI & Release workflows** ([ci.yml](../../.github/workflows/ci.yml), [release.yml](../../.github/workflows/release.yml)) | **DONE** *(remote run `NEEDS VERIFICATION`)* | Verified `uv sync --locked`, `npm ci && npm run build` prior to Chromium/packaging jobs, Playwright Chromium install, opt-in `online-package-check`, and manual `workflow_dispatch` PyPA Trusted Publishing (does not trigger on `push`). | Push to GitHub and verify first `ci.yml` pass. |
| 6 | **`pip-audit` & `npm audit` vulnerability scan** | **BLOCKED** *(offline rule)* / Partial Offline | `pip-audit` is not installed locally and requires PyPI/OSV outbound API calls; `npm --prefix packages/frontend audit --offline --json` ran offline across `128` npm packages returning `0` cached vulnerabilities, while live online `npm audit` against `registry.npmjs.org` requires explicit network authorization. | Run `uvx pip-audit` and `npm --prefix packages/frontend audit` in an authorized networked terminal or CI before PyPI release. |
| 7 | **Linux POSIX `uvloop` `0.24.0` license verification** | **NEEDS VERIFICATION** | `uvloop 0.24.0` is absent from Windows `.venv` and local WSL Python envs; local `uv` cache `.msgpack` only retains `Requires-Dist` strings without `License`. | On `ubuntu-latest` CI, inspect installed `.dist-info/METADATA` + `LICENSE*` for `uvloop` and update `THIRD_PARTY_NOTICES.md` if needed. |
| 8 | **`online-package-check` CI test readiness** | **DONE** *(remote execution `BLOCKED` locally)* | `@pytest.mark.online` on `test_g3_6_live_online_package_fetch_verify_browser_and_offline_reload` collects cleanly, skips offline locally, and runs in `.github/workflows/ci.yml` (`PYFRONT_RUN_ONLINE_PACKAGE_TEST=1`). | Dispatch `online-package-check` in CI after push. |
| 9 | **Target Git remote URL alignment** (`https://github.com/pyfront/pyfront.git`) | **DONE** *(remote reachability `NEEDS VERIFICATION`)* | Confirmed matching repo URLs (`https://github.com/pyfront/pyfront`) in [pyproject.toml](../../pyproject.toml), [README.md](../../README.md), and release docs; `.git` not initialized locally (`origin` unset). | Configure `origin` (`https://github.com/pyfront/pyfront.git`) during manual Git setup. |

---

## 2. Curated First-Commit File Inventory (`287` Files, `2,360,637` Bytes)

1. **Top-level (`12` files):** `.editorconfig`, `.gitattributes`, `.gitignore`, `CHANGELOG.md`, `CODE_OF_CONDUCT.md`, `CONTRIBUTING.md`, `LICENSE`, `README.md`, `SECURITY.md`, `THIRD_PARTY_NOTICES.md`, `pyproject.toml`, `uv.lock`
2. **`.github/` (`5` files):** `ISSUE_TEMPLATE/bug_report.yml`, `ISSUE_TEMPLATE/feature_request.yml`, `pull_request_template.md`, `workflows/ci.yml`, `workflows/release.yml`
3. **`docs/` (`87` files):** `INDEX.md`, `protocol.md`, `roadmap.md`, `risk-register.md`, `research-validation.md`, `api/public-api-reference.md`, `deployment/website-and-seo-readiness.md`, `graphics/2d-and-3d-tutorials.md`, `guides/*` (`6`), `architecture/*` (`34`, including [development-status.md](../architecture/development-status.md) preserving verified milestone summaries cleanly), `decisions/ADR-0001`–`ADR-0013` (`13`), `research/*` (`15`), `release/*` (`14`)
4. **`examples/` (`21` files):** All 12 example apps (`3d-*`, `canvas-drawing`, `graphics-playground`, `hello-world`, `hello-world-py/*`, `multipage-app/**`, `svg-*`, `vector-editor`)
5. **`experiments/` (`40` files):** Reproducible Python-in-browser (`pyodide/`, `micropython/`, `transcrypt/app.py`, `transcrypt/index.html`, `benchmarks/`, `results/`, `shared-demo/`, `README.md` with Transcrypt build commands, `package*.json`) and `graphics-2d/` (`bench_*.py`, `*_results.json`, `*_benchmarks.json`, `*_profile.json`)
6. **`packages/frontend/` (`18` files):** Archived legacy SolidJS/Vite source, tests, configs, `package.json`, `package-lock.json`
7. **`packages/python/` (`75` files):** Full Python framework (`pyfront/**`, `py.typed`, `browser_runtime/bridge/*.js` + `styles.css`)
8. **`tests/` (`29` files):** Full test suite (`e2e/`, `e2e_pyodide/`, `packaging/`, `phase_f/`, `phase_g/`, `phase_g3/`, `phase_h/`, `pyodide_runtime/`, `python/`)

### Excluded Artifacts & Reasons

- `deep-research-report (3).md` (`28,720` B): Unreviewed external raw download at repo root; architectural takeaways preserved in [research-validation.md](../research-validation.md).
- `experiments/browser-python/transcrypt/__target__/` (`8` generated JS/map files): Build outputs; source (`app.py`, `index.html`) and Transcrypt reproducibility commands remain in [experiments/browser-python/README.md](../../experiments/browser-python/README.md).
- `AGENT_PROGRESS.md`: Internal agent execution log; verified public technical milestones preserved in [development-status.md](../architecture/development-status.md).
- `.venv/`, `.pyfront/`, `dist/`, `node_modules/`, `packages/frontend/dist/`, `packages/python/pyfront/assets/`, `__pycache__/`, `.pytest_cache/`, `.ruff_cache/`: Generated environments, caches, runtime downloads, and regenerated Vite/wheel artifacts.

---

## 3. Exact Safe Commands for Initial Git Setup & First Push (Do Not Auto-Run)

```bash
cd D:\PYFRONT
git init -b main
git status
# Confirm none of .venv/, .pyfront/, dist/, node_modules/,
# packages/python/pyfront/assets/, deep-research-report (3).md,
# experiments/browser-python/transcrypt/__target__/, or AGENT_PROGRESS.md appear.

git add .
git status
git commit -m "chore: initial PyFront 0.1.0a0 alpha release under Apache-2.0"
git remote add origin https://github.com/pyfront/pyfront.git
git remote -v
git push -u origin main
```

---

## 4. J0 Post-Push Reconciliation (`2026-12-14`, Commit `5fb58ed`)

*(Preserves Section 1–3 pre-publication checklist above.)*

- **GitHub Push & CI Verification (`DONE`):** Pushed `6fa1dd7` -> `40720e1` -> `5fb58ed` to `https://github.com/pyfront/pyfront.git` (`main`) plus official Wiki (`https://github.com/pyfront/pyfront/wiki`); all 11 CI jobs (`python-core-matrix` Ubuntu/Windows/macOS × `3.11`/`3.14`, `browser-e2e-chromium` Ubuntu/Windows, `packaging-wheel-and-sdist`, `online-package-check`, `frontend-legacy-archive`) reported passing.
- **Item #6 Resolved (`DONE`):** Live `uvx pip-audit` (`0` vulnerabilities across 13 runtime + 14 dev packages, including POSIX `uvloop==0.24.0`) and `npm --prefix packages/frontend audit` (`0` vulnerabilities across 128 entries) executed on `2026-12-14`.
- **Item #7 Resolved (`DONE`):** Verified `uvloop==0.24.0` manylinux wheel `.dist-info/licenses/` -> dual `Apache-2.0 OR MIT`, updated `THIRD_PARTY_NOTICES.md` and `license-audit.md`.
- **Remaining PyPI / TestPyPI Distribution Status:**
  - **TestPyPI (`BLOCKED` for `pyfront`):** `test.pypi.org/pypi/pyfront/json` returns **HTTP 200** (`DolphinDB`, `0.0.1`–`0.0.2`), blocking `pyfront` on TestPyPI only.
  - **Production PyPI (`NEEDS VERIFICATION` — eligibility unconfirmed):** TestPyPI is a separate index and does **not** automatically reserve `pyfront` on production PyPI (`pypi.org/pypi/pyfront/json` -> `HTTP 404`). Production PyPI has `py-front` (`HTTP 200`); under PEP 503 (`pyfront` -> `pyfront`, `py-front` -> `py-front`), they are distinct, though PyPI's additional similarity/typosquatting checks leave production `pyfront` eligibility unconfirmed until checked directly on PyPI or confirmed by PyPI Support.
  - **TestPyPI Options:** Either (**A**) use a distinct temporary TestPyPI distribution name on test-only artifacts while preserving import package `pyfront`, or (**B**) skip TestPyPI to keep an identical distribution name and proceed with production PyPI eligibility verification + existing local/CI packaging evidence. Trusted Publishing (`testpypi` / `pypi` GitHub Environments + Pending Publishers) awaits owner setup.
- **J1.2 Canonical Distribution Update (`2026-12-14`):** Adopted **`pyfront-web`** as the canonical distribution name across TestPyPI and PyPI (`import pyfront`, CLI `pyfront`, and version `0.1.0a0` preserved), pinned `pypa/gh-action-pypi-publish` in `release.yml` to commit SHA `7245906fb61fa33a13554f9d5fb856fe61758086` (`v1.14.3`), added `uvx twine check --strict dist/*` + `sha256sum dist/*`, and updated environment URLs to `/p/pyfront-web`. Remaining external action: create Pending Trusted Publishers (`pyfront-web`) on TestPyPI & PyPI and configure GitHub `testpypi` & protected `pypi` environments.

---

## 5. Phase L Release Preparation (`0.1.0a1`, Base Commit `61e19c1`, `2026-12-15`)

- **Version Synchronization (`DONE` locally):** Updated `pyproject.toml`, `uv.lock` (`pyfront-web` only; dependencies unchanged), `pyfront.__version__`, `cli/templates.py`, tests, and current docs/issue template from `0.1.0a0` to `0.1.0a1` so TestPyPI and production PyPI publish aligned artifacts containing Phase K (`b307213`) and banner/CI fixes (`61e19c1`).
- **Release Workflow & Clean Packaging (`DONE` locally):** Preserved hardened OIDC [release.yml](../../.github/workflows/release.yml) unchanged; verified clean isolated `0.1.0a1` wheel/sdist build, `uvx --offline twine check --strict`, exclusion of `experiments/`, `pyfront_brand_assets/`, `.env`, `.venv/`, and local caches, and inclusion of `pyfront/assets/`, `bridge/`, `provisioning/`, `graphics3d/`, `LICENSE`, and `THIRD_PARTY_NOTICES.md`.
- **Remaining External / Manual Actions (`BLOCKED` on user approval & GitHub/PyPI UI):**
  1. Commit and push Phase L `0.1.0a1` updates to `main` and confirm [ci.yml](../../.github/workflows/ci.yml) passes.
  2. Verify GitHub `testpypi` / `pypi` (with Required Reviewers) Environments and corresponding Trusted Publishers for `pyfront-web` on TestPyPI & PyPI.
  3. Upload `docs/assets/brand/pyfront-repo-banner.png` in GitHub **Settings -> General -> Social preview**.
  4. Manually dispatch [release.yml](../../.github/workflows/release.yml) with `target=testpypi`, verify clean TestPyPI install (`0.1.0a1`), then approve/publish `target=pypi` and push tag `v0.1.0a1`.

## 6. Phase M Runtime-Loading Release Audit (`2026-12-17`)

- **Published version:** PyPI contains `pyfront-web==0.1.0a1` (uploaded `2026-12-16`). The earlier Phase L pending-action list is historical; this audit did not recheck GitHub environment, tag, or social-preview settings.
- **Release guard:** Runtime-loading changes in the current source are recorded under **Unreleased** in [CHANGELOG.md](../../CHANGELOG.md). The package version remains `0.1.0a1` by request; do not attempt to publish these changes under that already-used version. A maintainer must choose and approve a new version before a release build can be published.
- **Metadata owner input:** Distribution identity, Apache-2.0 license expression, Python floor, dependencies, and current repository/documentation URLs were verified. Author/maintainer metadata is absent, and no canonical official website URL was verified for a `Homepage` entry; do not invent either value.
- **Validation:** The online-enabled suite passed (`171 passed, 0 skipped`) with six intentional legacy-runtime deprecation warnings and one Starlette `TestClient` deprecation warning. The runtime-loading browser suite passed all six cases on Chromium, Firefox, and WebKit on Windows 11.
- **Operations:** No version bump, commit, push, merge, deployment, GitHub release, or package publication was performed.

## 7. Phase N `0.1.0a2` Release Candidate Validation

- **Version synchronization:** `pyproject.toml`, the root `pyfront-web` entry in `uv.lock`, `pyfront.__version__`, CLI output, generated-app minimum dependency, tests, and current documentation report `0.1.0a2`. Historical `0.1.0a1` entries remain unchanged.
- **Quality checks:** `uv run ruff check packages tests examples` passed; `uv run pyright` passed with 0 errors; `npm --prefix packages/frontend run typecheck` passed.
- **Full online test suite:** `$env:PYFRONT_RUN_ONLINE_PACKAGE_TEST='1'; $env:PYFRONT_PACKAGING_ALLOW_ONLINE='1'; uv run pytest -q` exited 0: 171 passed, 0 skipped, 7 warnings (one Starlette TestClient deprecation and six intentional legacy-runtime deprecation warnings).
- **Runtime browser E2E:** `uv run pytest -q -s tests/e2e_pyodide/test_runtime_loading_upgrade.py` exited 0: 6 passed across Chromium 160.0.8195.19, Firefox 162.0, and WebKit 27.2 on Windows 11. The tests cover cold/warm startup, runtime reuse, cache integrity/version transition, generated configuration, and Service Worker failure behavior.
- **Installed packaging test:** `$env:PYFRONT_PACKAGING_ALLOW_ONLINE='1'; uv run pytest -q -s tests/packaging/test_wheel_and_sdist.py` exited 0: 1 passed, including isolated wheel/sdist installs, generated applications, runtime asset serving, and browser checks.
- **Isolated build:** `uv build --wheel --sdist --out-dir D:\PYFRONT\.release-candidate-tmp` exited 0; existing `dist/` contents were not used or overwritten. Wheel and sdist both report `pyfront-web==0.1.0a2`. Required bridge assets (`main.js`, `worker.js`, `sw.js`, `styles.css`) are present in both. The wheel embeds README content in Core Metadata; the sdist contains `README.md` and `CHANGELOG.md`.
- **Artifact validation:** `uvx --from twine twine check --strict .release-candidate-tmp\pyfront_web-0.1.0a2-py3-none-any.whl .release-candidate-tmp\pyfront_web-0.1.0a2.tar.gz` passed for both artifacts.
- **Artifacts:** The candidate wheel and source distribution were built in an isolated output directory. Their final sizes and SHA-256 digests are reported separately rather than embedded in the source distribution, avoiding self-referential artifact metadata.
- **Performance observations:** Chromium cold/warm shell readiness was 107/61.4 ms; runtime readiness after shell was 5,647/952 ms; first/repeated Python execution was 92.1/81.2 ms. Five warm runtime asset responses were cache hits. Resource Timing reported 7,378 transfer-size bytes cold and 0 warm; the server's summed `Content-Length` was 6,348,531 bytes. These are not measurements of actual cold wire-transfer size. Results vary by browser and are observations, not guarantees.
- **Metadata owner input:** Author/maintainer fields and a canonical `Homepage` URL remain absent and were not invented. The wheel metadata otherwise reports the expected name, version, Python floor, Apache-2.0 license expression, dependencies, and repository/documentation/changelog/issues URLs.
- **Operations:** No commit, push, merge, rebase, deployment, GitHub release, upload, or package publication was performed.
