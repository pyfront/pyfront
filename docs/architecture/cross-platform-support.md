# PyFront Cross-Platform & Browser Compatibility

## Observed Verification Matrix

| Target / Environment | Execution Status | Verified Scope | Gaps / Conditions |
|---|---|---|---|
| **Windows 11 + CPython 3.14.9** | **Executed & Passed** | Full test suite (`pytest -v`), `ruff`, `pyright`, Chromium E2E, outside-repo wheel install, live jsDelivr G3.6 package test | Primary host environment |
| **Windows 11 + CPython 3.11.15** | **Executed & Passed** | `51` non-Playwright unit, CLI, protocol, ASGI/WebSocket, boundary, and lockfile tests (`6.98s`, offline `uv` venv) | `playwright` cp311 wheel unavailable offline locally |
| **Linux (WSL2 Ubuntu 24.04 + Python 3.12.3)** | **Executed & Passed (Core)** | Pure-Python client reactive/VDOM renderer, AST bundle collector, `pyfront.toml`, and `pyodide-lock.json` resolver (`WSL_LINUX_CORE_PASSED=True`) | Starlette/Uvicorn/Playwright not installed inside WSL offline |
| **Headless Chromium (`160.0.8195.19`)** | **Executed & Passed** | Full Pyodide `314.0.8` Worker, `PF_SNAP_V1` IDB snapshots, files/observers, crash recovery, `numpy`/`pydantic`/`packaging` | Primary E2E browser |
| **Microsoft Edge (Windows binary)** | **Executed & Passed** | Pyodide Worker boot, local state, WS `@app.server` RPC ([test_cross_browser.py](../../tests/phase_g3/test_cross_browser.py)) | Desktop Windows binary |
| **Google Chrome (Windows binary)** | **Executed & Passed** | Pyodide Worker boot, local state, WS `@app.server` RPC ([test_cross_browser.py](../../tests/phase_g3/test_cross_browser.py)) | Desktop Windows binary |
| **Mozilla Firefox (Windows headless Marionette)** | **Executed & Passed** | Pyodide Worker boot, local state, WS `@app.server` RPC ([test_cross_browser.py](../../tests/phase_g3/test_cross_browser.py)) | Desktop Windows binary; basic boot/click/RPC coverage |
| **Mobile Chromium (`Pixel 7` emulation)** | **Executed & Passed (Emulated)** | Mobile viewport/touch emulation, Pyodide Worker boot, click, WS RPC | Emulated in Chromium; not tested on real Android/iOS devices |
| **macOS (`macos-latest`) / Safari (WebKit)** | **Not Executed** | Configured in [`.github/workflows/ci.yml`](../../.github/workflows/ci.yml) only | No macOS host, Docker/act runner, or Safari/WebKit binary locally |
| **GitHub Actions Remote Runners** | **Not Executed** | Workflow YAML defined in `.github/workflows/ci.yml` | Remote `git push` not performed; no local `gh`/`act` runner |

## Automated CI Matrix

[`.github/workflows/ci.yml`](../../.github/workflows/ci.yml) defines automated cross-platform verification across `windows-latest`, `ubuntu-latest`, and `macos-latest` for Python `3.11` and `3.14`. CI definition alone is not treated as proof of support until remote runners execute.

## Browser Requirements & Known Constraints

1. **WebAssembly & Web Workers (Required):** Chrome, Edge, Chromium, and Firefox support Wasm module Workers without requiring `COOP`/`COEP` headers in PyFront's single-threaded Worker configuration.
2. **IndexedDB Snapshots:** Validated in Chromium; in private browsing modes or quota-exhausted storage (`QuotaExceededError`), PyFront clears corrupted/stale entries and degrades cleanly to cold initialization.
3. **Clipboard API:** `navigator.clipboard.writeText` / `readText` requires a secure context (`https://` or `localhost`/`127.0.0.1`) and browser permission; denied attempts raise explicit `PermissionError`.
4. **Browser CPython Limitations:** Client modules run on CPython compiled to `wasm32-emscripten` (`314.0.8`). Native server libraries (`sqlite3`, C extensions without Pyodide wheels, OS sockets/subprocesses) remain restricted to `@app.server` / CPython backend targets.
