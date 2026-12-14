# PyFront `0.1.0a0` Release Readiness Report

## A. Separate Readiness Verdicts

1. **Public GitHub Repository Release (`0.1.0a0` Alpha Source): `READY PENDING GIT INIT & PUSH`**
   - Source tree, root Apache 2.0 `LICENSE`, `README.md`, governance files (`CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, `SECURITY.md`, `CHANGELOG.md`, `THIRD_PARTY_NOTICES.md`), `.github/` templates + CI/release workflows, `pyproject.toml` (`https://github.com/pyfront/pyfront`), `tests/`, and `.gitignore`/`.gitattributes` are complete.
   - **Remaining step:** Initialize local git and push to the empty `https://github.com/pyfront/pyfront.git` repository.
2. **PyPI Alpha Distribution (`pyfront==0.1.0a0`): `NOT YET READY — BLOCKED BY EXTERNAL/NETWORK GATES`**
   - Locally built `.whl` and `.tar.gz` pass archive inspection, Apache 2.0 metadata checks, clean outside-repository installation, CLI flows, and real Chromium E2E across core UI, Canvas, SVG, and 3D WebGL2.
   - **Blockers:** Live PyPI package name availability for `pyfront` has not been queried locally (`offline` policy), CI `online-package-check` (`cdn.jsdelivr.net`) has not yet executed remotely, and TestPyPI/PyPI Trusted Publishing must be configured on PyPI + GitHub Environments.
3. **Official Public Marketing Website: `NOT READY FOR PYFRONT SELF-HOSTING YET (ALPHA SPAS ONLY)`**
   - PyFront currently serves a Pyodide loading shell (`#pf-shell-loader`) backed by ~`6.24 MB` gzip cold WebAssembly download before hydration; HTML SSR, static site export (`SSG`), `sitemap.xml`, `robots.txt`, and open-graph route metadata generation are not built ([website-and-seo-readiness.md](../deployment/website-and-seo-readiness.md)).
   - Recommended for interactive web apps, dashboards, tools, and 2D/3D experiences; not recommended as an SEO-critical public marketing site until Phase SSR/SSG lands.

---

## B. Completed Release Preparation Work

- **Packaging & Metadata:** Hardened `pyproject.toml` (`artifacts` forcing inclusion of compiled Vite assets + PEP 561 `packages/python/pyfront/py.typed`; strict `sdist` excludes; `[project.urls]`; classifiers; `pytest` `online` marker) and hardened `.gitignore` against `.pyfront/`, `dist` archives, and `.env`/key leaks.
- **Automated Clean-Install Verification:** Added [tests/packaging/test_wheel_and_sdist.py](../../tests/packaging/test_wheel_and_sdist.py) verifying `.whl` + `.tar.gz` contents, clean outside-repo isolated venv installs for both formats, onboarding (`pyfront create minimal` + `check app:app` + server health), and real Chromium Pyodide/Canvas/SVG/3D execution strictly from the isolated wheel venv.
- **Public Documentation & Onboarding Suite:** Authored `README.md`, [docs/INDEX.md](../INDEX.md), [public-api-reference.md](../api/public-api-reference.md), [2d-and-3d-tutorials.md](../graphics/2d-and-3d-tutorials.md), [multipage-forms-and-components.md](../guides/multipage-forms-and-components.md), [website-and-seo-readiness.md](../deployment/website-and-seo-readiness.md), and fixed Windows/POSIX cache paths in [getting-started.md](../guides/getting-started.md).
- **Open-Source Community, Security & CI Infrastructure:** Created `.editorconfig`, `.gitattributes`, `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, `SECURITY.md`, `CHANGELOG.md`, `THIRD_PARTY_NOTICES.md`, `docs/release/license-decision.md`, `.github/ISSUE_TEMPLATE/`, `.github/pull_request_template.md`, rewritten `.github/workflows/ci.yml` (Win/Linux/macOS × 3.11–3.14 + packaging + opt-in `online-package-check`), and manual `.github/workflows/release.yml`.

---

## C. Requirement Audit Summary

Full 19-row audit table: [release-readiness-audit.md](release-readiness-audit.md) (**16 `DONE`**, **1 `NEEDS VERIFICATION`** [`GitHub Actions CI` remote execution], **2 `BLOCKED`** [`Online package fetch` local network gate, `Public release readiness` external release/PyPI gates]).

---

## D. Exact Post-Edit Verification Results

| Check Command | Observed Result | Scope & Honest Notes |
|---|---|---|
| `uv run ruff check packages tests examples` | **Passed** (`All checks passed!`) | `0` issues across distributable code, tests, examples (`experiments/` has `147` pre-existing standalone benchmark prototype lint warnings excluded from packaging and `[tool.ruff] src`). |
| `uv run pyright` | **Passed** (`0 errors, 0 warnings, 0 informations`) | Full configured Python type check. |
| `node --check packages/python/pyfront/browser_runtime/bridge/*.js` | **Passed** (exit `0`) | All 6 bridge JS files (`anim.js`, `canvas.js`, `graphics3d.js`, `main.js`, `svg.js`, `worker.js`) syntactically valid. |
| `uv run pyfront runtime verify --three` | **Passed** (`0.187.0` OK) | Verified local self-hosted Three.js SHA-256 digests (`.pyfront/runtime/three/0.187.0`). |
| `npm --prefix packages/frontend run typecheck && test && build` | **Passed** (`4 passed` in `vitest`, Vite built `0.61s`) | Legacy reference archive builds clean and outputs `packages/python/pyfront/assets/`. |
| `uv run pytest -v` | **`113 passed, 1 skipped`** (`656.81s`) | Full Phase A–H4.6 + isolated wheel/sdist packaging suite passed on Windows 11 / Python 3.14.9. **1 skipped:** `test_g3_6_live_online_package_fetch_verify_browser_and_offline_reload` (`@pytest.mark.online`, `NOT RUN` locally without explicit network approval). |
| Doc code snippet & link check | **Passed** | `7` Python code blocks parsed cleanly via `ast.parse`; relative markdown links valid once release docs exist. |

---

## E. Built Distribution Archives (`dist/`)

- **`dist/pyfront-0.1.0a0-py3-none-any.whl` (`282,361` bytes / `275.7 KiB`):**
  - `82` archive entries: Python package (`pyfront`, `browser_runtime`, `graphics`, `svg`, `graphics3d`, `cli`, `deps`, `protocol`, `reactive`, `server`, `styling`, `legacy`), compiled Vite assets (`assets/.vite/manifest.json`, JS/CSS chunks), all 7 bridge assets (`bridge/*.js`, `styles.css`), `py.typed`, and `.dist-info` metadata. Zero Pyodide `.wasm`/Three.js vendor binaries bundled (~`6.24 MB`+ stays fetched on demand into local runtime cache). Zero `.venv`, `node_modules`, `.pyfront`, `experiments`, tests, or secrets leaked.
- **`dist/pyfront-0.1.0a0.tar.gz` (`469,632` bytes / ~`458.6 KiB`):**
  - Clean source archive including `pyproject.toml`, `README.md`, `CHANGELOG.md`, `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, `SECURITY.md`, `THIRD_PARTY_NOTICES.md`, `packages/`, `docs/`, `tests/`, and `examples/`. Excludes `.venv/`, `.pyfront/`, `node_modules/`, `experiments/`, `dist/`, `.env*`, and keys.

---

## F. Security & Privacy Summary

Detailed report: [security-audit.md](security-audit.md).
- **Verified controls:** Strict CSP (`'wasm-unsafe-eval'`, no `'unsafe-eval'`, `object-src 'none'`), HTML shell escaping, `hmac.compare_digest` session tokens, WS/upload `Origin` validation, bounded WS/upload payloads, sanitized upload filenames, path-traversal checks + dotfile/extension allowlist on `/assets/`, SVG XML sanitizer (`DOCTYPE`/script/`foreignObject`/URL blocking), AST boundary guard, and SHA-512/SHA-256 verification for cached Pyodide/Three.js/client wheels.
- **Not run locally:** Outbound `pip-audit` / `npm audit` advisory lookups (`offline` rule) and external penetration tests.

---

## G. Browser & OS Compatibility Summary

Detailed matrix: [browser-compatibility.md](browser-compatibility.md).
- **Tested on Windows 11:** Headless Playwright Chromium (`160`), Desktop Chrome (`158`), Microsoft Edge (`159`), Desktop Firefox (`159` Marionette for core/Canvas/SVG), Mobile Chromium (`Pixel 7` emulation for core/Canvas/SVG/H3).
- **Not tested:** macOS, Safari/WebKit, physical mobile devices, Firefox/Edge execution of H4 3D WebGL2 examples, and remote GitHub Actions runners (`ci.yml`).

---

## H. Explicit Blockers Requiring Owner Action Before Public Release

1. **Initial git history & push (`BLOCKED`):** `the repository root` currently has no `.git` repository (`fatal: not a git repository`). Initialize git locally and push to `https://github.com/pyfront/pyfront.git`.
2. **PyPI package name availability & Trusted Publishing (`BLOCKED`):** Perform an exact availability check for `pyfront` on https://pypi.org/project/pyfront/ (blocked locally by offline no-API policy) and configure PyPI + TestPyPI Trusted Publishers pointing to `.github/workflows/release.yml`.
3. **Live Online Pyodide CDN Validation (`NOT RUN` locally):** Run `PYFRONT_RUN_ONLINE_PACKAGE_TEST=1 uv run pytest -m online -v` in an authorized networked environment (or dispatch `online-package-check` in GitHub Actions) to verify `cdn.jsdelivr.net/pyodide/v314.0.8/full/` live fetching.
4. **POSIX `uvloop` `0.24.0` License Review (`NEEDS REVIEW` on Linux):** Verify `.dist-info/METADATA` for `uvloop` on Linux CI.

---

## I. Exact Manual Steps to Release When Ready

### 1. Finalize Git Repository
1. Initialize git locally, inspect status carefully (`git status` to ensure `.venv`, `.pyfront`, `.env`, `dist/`, `node_modules` remain untracked), commit, and push `main` to `https://github.com/pyfront/pyfront.git`.
2. On GitHub Actions, verify `ci.yml` passes across Linux/Windows/macOS and manually run the `online-package-check` trigger (`workflow_dispatch`).

### 2. Test on TestPyPI & Release on PyPI (Trusted Publishing)
1. Configure Trusted Publishers on **TestPyPI** (`testpypi` GitHub Environment) and **PyPI** (`pypi` GitHub Environment) for `.github/workflows/release.yml`.
2. Trigger `.github/workflows/release.yml` via GitHub Actions **`workflow_dispatch`** with `target = testpypi`.
3. Verify fresh installation from TestPyPI in a clean environment (`pip install -i https://test.pypi.org/simple/ --extra-index-url https://pypi.org/simple/ pyfront==0.1.0a0`).
4. Create and push tag `v0.1.0a0` / GitHub Release, then manually dispatch `.github/workflows/release.yml` with `target = pypi` (or upload verified `dist/*` from CI artifacts after approval).

---

## J. J0 Final Alpha Audit & TestPyPI Readiness (`2026-12-14`, Commit `5fb58ed`)

*(Preserves pre-publication Sections A–I above as historical context.)*

### Updated Release Verdicts
- **GitHub Source & Wiki (`0.1.0a0`, `5fb58ed`): `PASS`** — Public repo, official Wiki, Apache-2.0 licensing, and all 11 GitHub Actions CI jobs (including macOS `3.11`/`3.14` core, Ubuntu/Windows Chromium E2E, packaging, and live online Pyodide validation) have passed. (Note: Safari/WebKit browser E2E and physical mobile hardware remain untested.)
- **Package Security, Licensing & Fresh Build (`0.1.0a0`): `PASS`** — Live `pip-audit` (`0` CVEs across `13` runtime + `14` dev packages, including POSIX `uvloop==0.24.0`), live `npm audit` (`0` vulnerabilities across `128` entries), `uvloop 0.24.0` verified dual-licensed `Apache-2.0 OR MIT`, fresh `.whl` (`290,162` B) & `.tar.gz` (`488,636` B) inspected clean, and `tests/packaging/test_wheel_and_sdist.py` **PASSED** (`1 passed in 76.95s`).
- **TestPyPI (`name = "pyfront"`): `BLOCKED`** | **Production PyPI (`name = "pyfront"`): `NEEDS VERIFICATION`** —
  1. **TestPyPI Ownership Conflict (`BLOCKED` for `pyfront`):** `https://test.pypi.org/pypi/pyfront/json` returns **HTTP 200** (`author: DolphinDB`, `https://github.com/dolphindb/pyfront`, versions `0.0.1` and `0.0.2`). `pyfront` is already owned by DolphinDB on TestPyPI, so publishing `pyfront` directly to TestPyPI cannot succeed.
  2. **Index Independence:** TestPyPI is a separate package-index instance. Ownership of `pyfront` on TestPyPI does **not** automatically reserve or block `pyfront` on production PyPI.
  3. **Production PyPI Similarity Check (`NEEDS VERIFICATION` — NOT claimed unavailable):** `https://pypi.org/pypi/pyfront/json` and `/simple/pyfront/` return **HTTP 404** (no existing `pyfront` release). Production PyPI contains `py-front` (`author: Elijah Wilson`, `MIT`, FrontApp API wrapper). Under **PEP 503 normalization** (`pyfront` -> `pyfront`; `py-front` -> `py-front`), these two names are **not** identical; however, PyPI applies additional server-side name-similarity and typosquatting checks, so production `pyfront` publication eligibility remains **unconfirmed** until PyPI explicitly accepts/rejects registration (or PyPI Support confirms). Do not assume `pyfront` is unavailable on production PyPI without registry/Support confirmation.
  4. **Acceptable TestPyPI Strategies (do not alter production `[project].name` or `0.1.0a0` prematurely):**
     - **Option A:** Use a distinct, temporary TestPyPI distribution name and build test-only artifacts with that metadata while retaining the Python import package `pyfront`.
     - **Option B:** Skip TestPyPI if maintaining an identical production distribution name is more important, and proceed with production PyPI eligibility verification alongside existing local and CI packaging evidence (`test_wheel_and_sdist.py`).
  5. **Trusted Publisher & GitHub Environment Setup Required:** Configure Pending Trusted Publishers on TestPyPI (if using Option A) and PyPI (`owner: pyfront`, `repo: pyfront`, `workflow: release.yml`, environments `testpypi` / `pypi`), and add a manual required-reviewer approval rule to the GitHub `pypi` environment.
