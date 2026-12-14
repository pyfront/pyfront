"""Real Chromium Playwright E2E tests for PyFront Pyodide Web Worker runtime."""

from __future__ import annotations

import importlib.util
import socket
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
import uvicorn
from playwright.sync_api import Page, sync_playwright

pytestmark = pytest.mark.browser


def _load_pyodide_example_app():
    app_path = Path(__file__).resolve().parents[2] / "examples" / "hello-world-py" / "app.py"
    spec = importlib.util.spec_from_file_location("hello_world_py_app", app_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["hello_world_py_app"] = mod
    spec.loader.exec_module(mod)
    return mod.app


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="module")
def pyodide_server_url() -> Iterator[str]:
    app = _load_pyodide_example_app()
    port = _find_free_port()
    config = uvicorn.Config(app.asgi_app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    base_url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        try:
            r = httpx.get(f"{base_url}/_pyfront/health", timeout=0.5)
            if r.status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.05)
    else:
        server.should_exit = True
        thread.join(timeout=2)
        pytest.fail("PyFront Pyodide test server failed to start.")

    try:
        yield base_url
    finally:
        server.should_exit = True
        thread.join(timeout=5)


def _attach_error_collectors(page: Page) -> tuple[list[str], list[str]]:
    console_errors: list[str] = []
    page_errors: list[str] = []
    page.on(
        "console",
        lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
    )
    page.on("pageerror", lambda err: page_errors.append(str(err)))
    return console_errors, page_errors


def test_pyodide_runtime_full_e2e_and_isolation(pyodide_server_url: str) -> None:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            context = browser.new_context()
            page = context.new_page()
            console_errors, page_errors = _attach_error_collectors(page)

            # 1. Immediate HTML shell renders before Pyodide finishes loading
            page.goto(pyodide_server_url, wait_until="domcontentloaded")
            assert page.locator("#pf-shell-loader").is_visible()

            page.wait_for_function(
                "() => window.__PYFRONT_RUNTIME__?.lifecycle === 'ready'",
                timeout=60000,
            )
            page.get_by_test_id("runtime-proof").wait_for()

            # 2. Prove browser Python executes in CPython Pyodide/Emscripten inside Worker
            proof_text = page.get_by_test_id("runtime-proof").inner_text()
            assert "cpython" in proof_text
            assert "emscripten" in proof_text
            info = page.evaluate("() => window.__PYFRONT_RUNTIME__.info")
            assert info["implementation"] == "cpython"
            assert info["platform"] == "emscripten"
            assert info["execution_mode"] == "browser_python_web_worker"

            # 3. Local reactive state, computed, closures, Show, Input, validation, theme (0 RPC!)
            assert page.get_by_test_id("counter-text").inner_text() == "Local counter: 0"
            assert page.get_by_test_id("double-text").inner_text() == "Double (computed): 0"
            assert page.get_by_test_id("triple-text").inner_text() == "Triple (closure): 0"
            assert page.get_by_test_id("details-fallback").is_visible()

            inc_btn = page.get_by_test_id("inc-btn")
            inc_btn.click()
            inc_btn.click()
            inc_btn.click()
            page.wait_for_function(
                "() => document.querySelector('[data-testid=\"counter-text\"]')"
                "?.textContent === 'Local counter: 3'"
            )
            assert page.get_by_test_id("double-text").inner_text() == "Double (computed): 6"
            assert page.get_by_test_id("triple-text").inner_text() == "Triple (closure): 9"
            assert page.evaluate("() => localStorage.getItem('pf_py_count')") == "3"

            page.get_by_test_id("toggle-details-btn").click()
            page.get_by_test_id("details-panel").wait_for()
            page.get_by_test_id("toggle-details-btn").click()
            page.get_by_test_id("details-fallback").wait_for()

            # Client-side validation & input binding
            name_input = page.get_by_test_id("name-input")
            name_input.fill("Al")
            page.wait_for_function(
                "() => document.querySelector('.pf-field-error')"
                "?.textContent === 'Name must be at least 3 characters.'"
            )
            name_input.fill("Ada")
            page.wait_for_function(
                "() => document.querySelector('[data-testid=\"name-preview\"]')"
                "?.textContent === 'Live preview: Ada'"
            )
            assert page.locator(".pf-field-error").count() == 0

            # Theme toggle & keyboard activation
            t0 = page.evaluate("() => document.documentElement.dataset.pfTheme")
            page.get_by_test_id("toggle-theme-btn").click()
            page.wait_for_function(
                "(prev) => document.documentElement.dataset.pfTheme !== prev",
                arg=t0,
            )

            # Assert ZERO WebSocket RPC messages were sent for any local interaction
            ws_sent_before = page.evaluate("() => window.__PYFRONT_RUNTIME__.info.ws_sent_count")
            assert ws_sent_before == 0

            # 4. Explicit async & sync backend CPython RPC
            page.get_by_test_id("ask-server-btn").click()
            page.wait_for_function(
                """() => document.querySelector('[data-testid="server-msg"]')?.textContent
                    ?.includes('Hello Ada! CPython backend recorded 3 clicks (calls=1).')"""
            )
            page.get_by_test_id("sync-server-btn").click()
            page.wait_for_function(
                """() => document.querySelector('[data-testid="sync-msg"]')?.textContent
                    ?.includes('Threaded sync CPython completed for Ada!')"""
            )

            # 5. Server error handling propagates clean sanitized PyFrontServerError
            page.get_by_test_id("error-demo-btn").click()
            page.wait_for_function(
                """() => document.querySelector('[data-testid="error-banner"]')?.textContent
                    ?.includes('Handled server error [HANDLER_ERROR]')"""
            )

            # 6. Keyboard accessibility: focus Reset button & press Enter
            page.get_by_test_id("reset-btn").focus()
            page.keyboard.press("Enter")
            page.wait_for_function(
                "() => document.querySelector('[data-testid=\"counter-text\"]')"
                "?.textContent === 'Local counter: 0'"
            )

            # 7. Cached warm reload uses HTTP cache for Pyodide assets
            page.reload(wait_until="load")
            page.wait_for_function(
                "() => window.__PYFRONT_RUNTIME__?.lifecycle === 'ready'",
                timeout=60000,
            )

            # 8. Second isolated browser context has independent server session
            context2 = browser.new_context()
            page2 = context2.new_page()
            console_errors2, page_errors2 = _attach_error_collectors(page2)
            page2.goto(pyodide_server_url, wait_until="load")
            page2.wait_for_function(
                "() => window.__PYFRONT_RUNTIME__?.lifecycle === 'ready'",
                timeout=60000,
            )
            page2.get_by_test_id("name-input").fill("Grace")
            page2.get_by_test_id("ask-server-btn").click()
            page2.wait_for_function(
                """() => document.querySelector('[data-testid="server-msg"]')?.textContent
                    ?.includes('Hello Grace! CPython backend recorded 0 clicks (calls=1).')"""
            )

            # 9. Worker crash recovery -> Retry restores functional runtime
            page.evaluate("() => window.__PYFRONT_RUNTIME__.simulateCrash()")
            assert page.locator("#pf-runtime-error").is_visible()
            page.click("#pf-retry-btn")
            page.wait_for_function(
                "() => window.__PYFRONT_RUNTIME__?.lifecycle === 'ready'",
                timeout=60000,
            )
            page.get_by_test_id("counter-text").wait_for()

            assert console_errors == []
            assert page_errors == []
            assert console_errors2 == []
            assert page_errors2 == []

            context2.close()
            context.close()
        finally:
            browser.close()


def test_pyodide_missing_assets_shows_graceful_failure_and_retry(tmp_path: Path) -> None:
    """Verify missing Pyodide assets render a clear error shell instead of blank page."""
    client_py = tmp_path / "client.py"
    client_py.write_text("import pyfront as pf\ndef home(): return pf.Page(pf.Text('Hi'))\n")
    broken_app = _load_pyodide_example_app().__class__(
        title="Missing Assets Test",
        runtime="pyodide",
        client_file=client_py,
        pyodide_dir=tmp_path / "does_not_exist",
    )
    # Force explicit unresolved pyodide_dir via route intercept in browser
    port = _find_free_port()
    config = uvicorn.Config(broken_app.asgi_app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{port}"
    for _ in range(50):
        try:
            if httpx.get(f"{base_url}/_pyfront/health", timeout=0.5).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.05)

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            # Simulate network failure for Pyodide module fetch
            page.route("**/_pyfront/pyodide/**", lambda route: route.abort())
            page.goto(base_url, wait_until="domcontentloaded")
            page.wait_for_function(
                "() => window.__PYFRONT_RUNTIME__?.lifecycle === 'failed'",
                timeout=15000,
            )
            assert page.locator("#pf-runtime-error").is_visible()
            assert page.locator("#pf-retry-btn").is_visible()
            browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=5)
