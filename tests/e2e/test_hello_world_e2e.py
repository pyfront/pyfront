"""Real-browser Playwright E2E tests for PyFront Phase 1 vertical slice."""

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


def _load_example_app():
    app_path = Path(__file__).resolve().parents[2] / "examples" / "hello-world" / "app.py"
    spec = importlib.util.spec_from_file_location("hello_world_app", app_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["hello_world_app"] = mod
    spec.loader.exec_module(mod)
    return mod.app


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="module")
def live_server_url() -> Iterator[str]:
    app = _load_example_app()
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
        pytest.fail("PyFront test server failed to start in time.")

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


def test_phase1_vertical_slice_browser_e2e(live_server_url: str) -> None:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            context = browser.new_context()
            page = context.new_page()
            console_errors, page_errors = _attach_error_collectors(page)

            page.goto(live_server_url, wait_until="networkidle")
            page.get_by_test_id("counter-text").wait_for()
            page.wait_for_function(
                "() => window.__PYFRONT_DEBUG__?.metrics?.status === 'connected'"
            )

            assert page.get_by_test_id("counter-text").inner_text() == "Local counter: 0"
            assert page.get_by_test_id("details-fallback").is_visible()

            # 1. Pure browser-local interactions must emit 0 WebSocket frames
            inc_btn = page.get_by_test_id("inc-btn")
            inc_btn.click()
            inc_btn.click()
            inc_btn.click()
            assert page.get_by_test_id("counter-text").inner_text() == "Local counter: 3"

            page.get_by_test_id("toggle-details-btn").click()
            assert page.get_by_test_id("details-panel").is_visible()
            page.get_by_test_id("toggle-details-btn").click()
            assert page.get_by_test_id("details-fallback").is_visible()

            page.get_by_test_id("name-input").fill("Ada")
            assert page.get_by_test_id("name-preview").inner_text() == "Live preview: Ada"

            ws_sent_before_server = page.evaluate(
                "() => window.__PYFRONT_DEBUG__.metrics.wsSentCount"
            )
            assert ws_sent_before_server == 0

            # 2. Explicit async Python callback via WebSocket
            page.get_by_test_id("ask-server-btn").click()
            page.wait_for_function(
                """() => document.querySelector('[data-testid="server-msg"]')?.textContent
                    ?.includes('Hello Ada! Python recorded 3 local clicks (session calls: 1).')"""
            )
            assert (
                page.evaluate("() => window.__PYFRONT_DEBUG__.metrics.wsSentCount") == 1
            )

            # 3. Explicit threaded sync Python callback via WebSocket
            page.get_by_test_id("sync-server-btn").click()
            page.wait_for_function(
                """() => document.querySelector('[data-testid="sync-msg"]')?.textContent
                    ?.includes('Threaded sync task completed for Ada!')"""
            )
            assert (
                page.evaluate("() => window.__PYFRONT_DEBUG__.metrics.wsSentCount") == 2
            )

            # 4. Local light/dark theme toggle (0 extra WS messages)
            initial_theme = page.evaluate("() => document.documentElement.dataset.pfTheme")
            page.get_by_test_id("toggle-theme-btn").click()
            toggled_theme = page.evaluate("() => document.documentElement.dataset.pfTheme")
            assert toggled_theme != initial_theme
            assert (
                page.evaluate("() => window.__PYFRONT_DEBUG__.metrics.wsSentCount") == 2
            )

            # 5. Keyboard accessibility: focus Reset button and activate with Enter
            reset_btn = page.get_by_test_id("reset-btn")
            reset_btn.focus()
            page.keyboard.press("Enter")
            assert page.get_by_test_id("counter-text").inner_text() == "Local counter: 0"

            # 6. Second isolated browser context has independent server session
            context2 = browser.new_context()
            page2 = context2.new_page()
            console_errors2, page_errors2 = _attach_error_collectors(page2)
            page2.goto(live_server_url, wait_until="networkidle")
            page2.wait_for_function(
                "() => window.__PYFRONT_DEBUG__?.metrics?.status === 'connected'"
            )
            page2.get_by_test_id("ask-server-btn").click()
            page2.wait_for_function(
                """() => document.querySelector('[data-testid="server-msg"]')?.textContent
                    ?.includes(
                        'Hello Developer! Python recorded 0 local clicks (session calls: 1).'
                    )"""
            )

            assert console_errors == []
            assert page_errors == []
            assert console_errors2 == []
            assert page_errors2 == []

            context2.close()
            context.close()
        finally:
            browser.close()
