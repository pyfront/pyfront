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

---

## K. J1 & J1.1 PyPI Publishing Preparation & Trusted Publishing Audit (`2026-12-14`, Commit `b2281db`)

*(Preserves historical Sections A–J above.)*

1. **TestPyPI Project-Name Conflict:** `https://test.pypi.org/pypi/pyfront/json` and `/simple/pyfront/` return **HTTP 200** (`DolphinDB`, `0.0.1`–`0.0.2`, `https://github.com/dolphindb/pyfront`). Publishing `pyfront` to TestPyPI is blocked on that separate index.
2. **Production PyPI Name Policy & `py-front` Analysis (`pyfront` Unconfirmed / Likely Similarity Conflict):**
   - `https://pypi.org/pypi/pyfront/json` and `/simple/pyfront/` return **HTTP 404** (no currently published `pyfront` project).
   - Existing `py-front` on production PyPI: version `0.0.5` (`Elijah Wilson`, MIT, `"Simple API wrapper for Front."`, `https://github.com/tizz98/py-front`, last uploaded `2018-11-03T22:20:39.893861Z`).
   - **PEP 503 vs Warehouse `ultranormalize_name`:** Under PEP 503 distribution normalization (`re.sub(r"[-_.]+", "-", name).lower()`), `pyfront` -> `pyfront` and `py-front` -> `py-front` (distinct). However, PyPI Warehouse enforces stricter anti-typosquatting similarity checks (`ultranormalize_name`: strips `.`, `_`, `-` and maps `o`/`O` -> `0`, `l`/`I` -> `1`), collapsing **both** `pyfront` and `py-front` to `pyfr0nt`. Because `py-front` is registered, registering `pyfront` on production PyPI is **likely to be rejected** with `HTTP 400 The name 'pyfront' is too similar to an existing project`, though neither rejection nor acceptance is guaranteed until PyPI evaluates registration or PyPI Support confirms under PEP 541.
   - **Pending Trusted Publisher Limitations:** Pending publishers do **not** reserve a project name before the first successful upload, become invalidated if another account claims the name first, and do **not** bypass Warehouse's similarity, stdlib-conflict, or prohibited-name protections.
3. **Ranked Permanent Distribution-Name Candidates (Preserving `PyFront` Brand & `import pyfront` Across TestPyPI + PyPI):**
   - Candidates verified via live GET (`2026-12-14`) returning `HTTP 404` on PyPI JSON/Simple, TestPyPI JSON/Simple, and collapsed/hyphenated similarity variants (`pyfront<x>` / `py-front-<x>`):
     1. `pyfront-web` *(recommended first alternative if `pyfront` is rejected by Warehouse similarity checks; clean web/Wasm framing, `404` on all probed endpoints)*
     2. `pyfront-framework` *(explicit brand identity; `404` on all probed endpoints)*
     3. `pyfront-ui` *(concise UI-framework identity; `404` on all probed endpoints)*
     4. `pyfront-app` / `pyfront-core` *(both `404` on all probed endpoints)*
   - *(Note: `HTTP 404` proves no live release exists; prohibited-word or deleted-name locks inside Warehouse can only be checked definitively during PyPI project registration.)*
4. **Strategy Comparison (TestPyPI Temporary Name vs Production-Only):**
   - **Strategy A (Temporary TestPyPI Name — Not Implemented):** Requires altering distribution name metadata during a test build while keeping import package `pyfront`; tests non-canonical metadata and does not resolve production `pyfront` eligibility. Choosing a single canonical distribution name (or resolving `pyfront` eligibility first) avoids divergent metadata across TestPyPI and PyPI.
   - **Strategy B (Preserve `pyfront`, Skip TestPyPI Until Name Decision):** Preserves canonical `pyfront==0.1.0a0` metadata untouched, relies on isolated wheel/sdist installation tests (`tests/packaging/test_wheel_and_sdist.py`) and `uvx twine check --strict dist/*` (`PASSED`), and verifies production `pyfront` eligibility before human-approved publishing.
5. **Independently Verified Existing `dist/` Artifacts (`hashlib.sha256` & `Get-FileHash`, Unmodified):**
   - `dist/pyfront-0.1.0a0-py3-none-any.whl`: `290,162` B (`2026-12-14 22:34:43`), SHA-256 `f140b82ddea2813f9899de5d3a2af9d5d73dd2b7d693b6d65d6e60c454783364`
   - `dist/pyfront-0.1.0a0.tar.gz`: `488,636` B (`2026-12-14 22:34:41`), SHA-256 `74cb3e39b6f89a719414b1d4eda8a9d54d8994d4a53c7622456fc7bf559e43a7`
   - *(Correction note: an earlier draft report misprinted the trailing characters of the `.tar.gz` digest; both 64-hex digests above were independently recalculated and verified identically via Python `hashlib` and PowerShell `Get-FileHash`.)*
6. **Trusted Publishing Workflow Audit & Hardening Recommendations (`.github/workflows/release.yml`):**
   - Verified valid YAML, `workflow_dispatch`-only trigger, workflow-level `permissions: contents: read`, OIDC `id-token: write` scoped strictly to `publish-testpypi` (`environment: testpypi`, `repository-url: https://test.pypi.org/legacy/`) and `publish-pypi` (`environment: pypi`), `needs: build-distributions`, and automatic PEP 740 publish attestations via `pypa/gh-action-pypi-publish`.
   - Recommended hardening patch (not applied in J1.1): pin `pypa/gh-action-pypi-publish` from mutable `@release/v1` to verified commit SHA `7245906fb61fa33a13554f9d5fb856fe61758086` (`v1.14.3`), and run `uvx twine check --strict dist/*` + SHA-256 logging on the exact `dist/*` files uploaded to `pyfront-distributions` inside `build-distributions`.
7. **Exact Trusted Publisher & Human Approval Gate:**
   - **GitHub Environments (`https://github.com/pyfront/pyfront/settings/environments`):** Create `pypi` (with **Required reviewers** and **`main`**-only deployment branch restriction) and `testpypi` (restrict to `main` if used). Remote GitHub Environment rules could **not** be verified locally (`gh` CLI is not installed).
   - **PyPI Pending Publisher Fields:** Owner `pyfront`, Repository `pyfront`, Workflow `release.yml`, Environment `pypi`, Project Name *(decided canonical name: verify `pyfront` eligibility first or select e.g. `pyfront-web`)*.

---

## L. J1.2 Canonical Distribution Rename (`pyfront-web`) & Workflow Hardening (`2026-12-14`)

*(Preserves historical Sections A–K above.)*

1. **Canonical Identity Preserved:**
   - Package-index distribution name: **`pyfront-web`** (`0.1.0a0`, `Apache-2.0`, `Requires-Python: >=3.11`).
   - Python import namespace (`import pyfront`), CLI command (`pyfront`), product brand (`PyFront`), and GitHub repository (`https://github.com/pyfront/pyfront`) remain unchanged.
2. **Metadata, Template & Workflow Updates:**
   - Updated [pyproject.toml](../../pyproject.toml), [uv.lock](../../uv.lock) (`pyfront` -> `pyfront-web` only; zero dependency version changes), [templates.py](../../packages/python/pyfront/cli/templates.py), [test_wheel_and_sdist.py](../../tests/packaging/test_wheel_and_sdist.py), [README.md](../../README.md), [getting-started.md](../guides/getting-started.md), [overview.md](../architecture/overview.md), [CHANGELOG.md](../../CHANGELOG.md), and `docs/release/*`.
   - Hardened [.github/workflows/release.yml](../../.github/workflows/release.yml): pinned `pypa/gh-action-pypi-publish` to commit SHA `7245906fb61fa33a13554f9d5fb856fe61758086` (`v1.14.3`), added `uvx twine check --strict dist/*` and `sha256sum dist/*` inside `build-distributions`, updated environment URLs to `/p/pyfront-web`, kept `workflow_dispatch` (`default: testpypi`), scoped `id-token: write` to publishing jobs, and kept `pypi` / `testpypi` environments separate.
3. **New `pyfront-web` Artifacts Built Outside `dist/` (`pyfront_web-0.1.0a0-*`):**
   - `pyfront_web-0.1.0a0-py3-none-any.whl`: **`290,284` B**, SHA-256 `df3e722a3da8de6f20380fe221bb7e293a9cff4f3bcc439bf4642a31edf90810` (`uvx twine check --strict` **PASSED**)
   - `pyfront_web-0.1.0a0.tar.gz`: **`494,447` B**, SHA-256 `573d89ae7e67ec2e28f27b7035a739b99b16075bcba1e5ed717cf52847fe10ff` (`uvx twine check --strict` **PASSED**)
   - Legacy pre-rename artifacts in `dist/` (`pyfront-0.1.0a0-*`) remain untouched (`do not publish`).
4. **Full Local Verification Suite (`2026-12-14`):**
   - `uv run ruff check packages tests examples` -> **Passed** (`All checks passed!`)
   - `uv run pyright` -> **Passed** (`0 errors, 0 warnings, 0 informations`)
   - JS bridge `node --check` (`6` files) -> **Passed**
   - `uv run pyfront runtime verify` & `--three` -> **Passed** (`Pyodide 314.0.8` & `Three.js 0.187.0` SHA-256 OK)
   - `npm --prefix packages/frontend run typecheck && npm --prefix packages/frontend test` -> **Passed** (`4 passed` in `2` files)
   - `uv run pytest -v -m "not browser and not runtime_assets and not online"` -> **`73 passed, 44 deselected`** (`3.05s`)
   - `uv run pytest -v -m "not online"` -> **`116 passed, 1 deselected`** (`694.73s`; includes `tests/packaging/test_wheel_and_sdist.py`, verifying isolated `pyfront_web` wheel/sdist installs, `importlib.metadata.version("pyfront-web") == "0.1.0a0"`, `import pyfront`, CLI, and 4 Chromium E2E apps). *(Note: `1` `@pytest.mark.online` test deselected locally; covered in CI `online-package-check`.)*
5. **Registry & Future Trusted Publisher Values:**
   - `https://pypi.org/pypi/pyfront-web/json`, `/simple/pyfront-web/`, `https://test.pypi.org/pypi/pyfront-web/json`, and `/simple/pyfront-web/` all returned **HTTP 404** (`2026-12-14`).
   - Exact Pending Trusted Publisher values (for both TestPyPI and PyPI): Project **`pyfront-web`**, Owner **`pyfront`**, Repository **`pyfront`**, Workflow **`release.yml`**, Environments **`testpypi`** (optional/staging) and **`pypi`** (with **Required reviewers** + **`main`** branch restriction).

---

## M. Phase L Alpha Release Preparation (`0.1.0a1`, Base Commit `61e19c1`, `2026-12-15`)

*(Preserves historical `0.1.0a0` Sections A–L above.)*

1. **Why Version Synchronized to `0.1.0a1`:**
   - Commits `b307213` (Phase K automatic provisioning engine, `pyfront setup`, atomic caches/locks, CLI improvements, transparent brand logos) and `61e19c1` (official `docs/assets/brand/pyfront-repo-banner.png` in `README.md` and CI-safe canonical SHA-256 brand asset verification) landed on `main` after the `0.1.0a0` distribution baseline (`0d4530c`).
   - Synchronized [pyproject.toml](../../pyproject.toml), [__init__.py](../../packages/python/pyfront/__init__.py), [uv.lock](../../uv.lock) (`pyfront-web` entry only), [templates.py](../../packages/python/pyfront/cli/templates.py), tests, and user-facing docs cleanly to **`0.1.0a1`** so the next TestPyPI and production PyPI releases ship identical artifacts without colliding with or diverging from `0.1.0a0`.
2. **Release Workflow Audit ([.github/workflows/release.yml](../../.github/workflows/release.yml)):**
   - Verified `workflow_dispatch`-only trigger (`target`: `'testpypi'` | `'pypi'`, default `'testpypi'`), workflow-level `permissions: contents: read`, frontend ESM build (`npm ci && npm run build`), verified self-hosted runtime fetches + SHA-256 checks, `uv build --wheel --sdist --out-dir dist`, isolated wheel/sdist test (`tests/packaging/test_wheel_and_sdist.py`), `uvx twine check --strict dist/*`, `sha256sum dist/*`, scoped `id-token: write` on `publish-testpypi` (`environment: testpypi`) and `publish-pypi` (`environment: pypi`), and commit-SHA pinned `pypa/gh-action-pypi-publish@7245906fb61fa33a13554f9d5fb856fe61758086` (`v1.14.3`). No workflow security changes were needed or applied.
   - Note: Because [release.yml](../../.github/workflows/release.yml) uses manual `workflow_dispatch`, Git tag parity (`v0.1.0a1` after release approval) is manual rather than tag-triggered.
3. **Outstanding Manual GitHub & Release Gates:**
   - Verify/confirm `testpypi` (`main` branch rule) and `pypi` (`main` branch rule + **Required reviewers**) GitHub Environments, plus matching Trusted Publishers (`pyfront-web`) on TestPyPI and production PyPI (not verifiable locally without network/API calls).
   - Upload `docs/assets/brand/pyfront-repo-banner.png` manually under GitHub **Settings -> General -> Social preview**.
   - Commit and push Phase L `0.1.0a1` synchronization to `main` once approved, confirm `ci.yml` passes, then dispatch `release.yml` with `target = testpypi` before `target = pypi` and tag `v0.1.0a1`.
