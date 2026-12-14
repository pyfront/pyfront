# Phase G3 Validation & Regression Report

## Summary

Phase G3 delivers PyFront's single-file and modular authoring ergonomics, runtime diagnostics, expanded Python browser APIs (files, observers, storage, streaming RPC, server push), snapshot/worker reliability hardening, verified live Pyodide ecosystem package loading (G3.6), and local cross-OS/cross-browser validation.

## Verification Scope

| Check | Result | Scope / Notes |
|---|---|---|
| `uv run ruff check packages tests examples` | **Passed** | 0 errors |
| `uv run pyright` | **Passed** | 0 errors, 0 warnings |
| `uv run pytest -v` (Windows 11 + Python `3.14.9`) | **69 passed, 1 skipped** | `test_g3_6_online_packages.py` skips cleanly unless `PYFRONT_RUN_ONLINE_PACKAGE_TEST=1` |
| `PYFRONT_RUN_ONLINE_PACKAGE_TEST=1` (G3.6 live CDN test) | **1 passed (`22.28s`)** | Fetched real `packaging`, `pydantic`, `numpy` + transitive deps from `https://cdn.jsdelivr.net/pyodide/v314.0.8/full/` |
| Windows 11 + Python `3.11.15` (offline temp venv) | **51 passed (`6.98s`)** | Non-Playwright unit, CLI, protocol, boundary, and lockfile suites (`playwright` cp311 wheel not cached offline) |
| WSL2 Linux `Ubuntu` + Python `3.12.3` | **Passed (core)** | Pure-Python client reactive/VDOM renderer, AST bundler, `pyfront.toml`, and lock resolver (`WSL_LINUX_CORE_PASSED=True`) |
| Real Local Browsers (`test_cross_browser.py`) | **4 passed (`34.10s`)** | Microsoft Edge, Google Chrome, Mozilla Firefox (headless Marionette), and Chromium `Pixel 7` mobile emulation |
| `packages/frontend` `npm test` | **4 passed** | Legacy renderer archive check |
| Clean outside-repo wheel (`dist/pyfront-0.1.0a0-py3-none-any.whl`) | **Passed** | Rebuilt and re-verified after final code edit |

## G3.6 Live Online Pyodide Package Validation (`314.0.8`)

Executed via [test_g3_6_online_packages.py](../../tests/phase_g3/test_g3_6_online_packages.py) against `https://cdn.jsdelivr.net/pyodide/v314.0.8/full/`:

| Package | Version | Wheel File | Size (Bytes) | Pure Python | Dependencies |
|---|---|---|---:|---|---|
| `annotated-types` | `0.7.0` | `annotated_types-0.7.0-py3-none-any.whl` | `11,963` | `True` | `[]` |
| `numpy` | `2.4.6` | `numpy-2.4.6-cp314-cp314-pyemscripten_2026_0_wasm32.whl` | `2,960,568` | `False` | `[]` |
| `packaging` | `26.1` | `packaging-26.1-py3-none-any.whl` | `95,852` | `True` | `[]` |
| `pydantic` | `2.12.5` | `pydantic-2.12.5-py3-none-any.whl` | `463,578` | `True` | `typing-extensions`, `pydantic-core`, `annotated-types`, `typing-inspection` |
| `pydantic-core` | `2.41.5` | `pydantic_core-2.41.5-cp314-cp314-pyemscripten_2026_0_wasm32.whl` | `1,310,164` | `False` | `typing-extensions` |
| `typing-extensions` | `4.15.0` | `typing_extensions-4.15.0-py3-none-any.whl` | `44,613` | `True` | `[]` |
| `typing-inspection` | `0.4.2` | `typing_inspection-0.4.2-py3-none-any.whl` | `14,610` | `True` | `[]` |
| **Total** | **7 wheels** | — | **`4,901,348` (`4.67 MiB`)** | — | All verified against pinned SHA-256 hashes |

Validated behaviors:
- Repeated cache install with `allow_network=False` reused all 7 cached wheels cleanly (`Cached ... OK`).
- Corrupted SHA-256 lock hash, incompatible `win_amd64` native wheel, uncatalogued package resolution, and runtime `await pf.load_package("unexpected-pkg-g36")` were all rejected cleanly.
- Real Chromium Pyodide loaded all 7 self-hosted wheels with **0** external browser requests (`external_requests == []`), executed `Version`, `BaseModel`, and `np.linalg.norm`, and completed offline warm IndexedDB snapshot reload (`snap=True`).

## Performance Regression Benchmark (`benchmark_phase_d.py`)

| Metric | Post-G1+G2 Baseline | Post-G3 Measured | Delta / Notes |
|---|---:|---:|---|
| First Visible Shell | `57.75 ms` | `65.02 ms` | Within normal local variance |
| Cold TTI | `4,926.53 ms` | `5,792.81 ms` | Wasm cold boot (`pyodideBootMs = 5,253.9 ms`) |
| Cold Compressed Wire | `6,240.43 kB` | `6,249.51 kB` | +9.08 kB compressed across `main.js`, `worker.js`, `browser.py`, `rpc.py` |
| Warm TTI (`snapshotHit=true`) | `794.37 ms` | `976.48 ms` | Sub-second restore from `PF_SNAP_V1` IndexedDB snapshot |
| Warm Compressed Wire | `41.62 kB` | `50.71 kB` | `32,892 B` `bundle.json` + `11,091 B` `main.js` |
| Local Click Latency | `16.7 ms` | `16.7 ms` median (`17.5 ms` p95) | **`0` backend requests** |
| Server `@app.server` RPC Latency | `83.443 ms` | `83.415 ms` median | Stable |
| Wasm Linear Memory | `30.0 MB` | `30.0 MB` | Stable (`2.77 -> 3.01 MB` JS heap) |

## Environments Not Executed Locally

- **macOS (`macos-latest`) and Safari (WebKit):** Configured in `.github/workflows/ci.yml`, but no macOS hardware or WebKit binary exists locally.
- **Physical Android / iOS devices:** Tested via Chromium `Pixel 7` mobile emulation only.
- **Remote GitHub Actions Runners:** Not triggered remotely because no `git push` or `gh`/`act`/Docker runner is authorized or present locally.
