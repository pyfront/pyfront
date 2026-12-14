"""Real Chromium Playwright E2E test for Phase F multipage Python-native application."""

from __future__ import annotations

import importlib.util
import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
import uvicorn
from playwright.sync_api import Page, expect, sync_playwright

pytestmark = pytest.mark.browser


def _load_multipage_app():
    app_dir = Path(__file__).resolve().parents[2] / "examples" / "multipage-app"
    app_path = app_dir / "app.py"
    spec = importlib.util.spec_from_file_location("multipage_example_app", app_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.app


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="module")
def multipage_server_url() -> Iterator[str]:
    app = _load_multipage_app()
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
        pytest.fail("Multipage PyFront server failed to start.")

    try:
        yield base_url
    finally:
        server.should_exit = True
        thread.join(timeout=5)


def _wait_ready(page: Page) -> None:
    page.wait_for_function(
        "() => window.__PYFRONT_RUNTIME__ && window.__PYFRONT_RUNTIME__.lifecycle === 'ready'",
        timeout=30000,
    )


def test_multipage_app_routing_forms_for_modal_query_and_error_boundary(
    multipage_server_url: str,
) -> None:
    console_errors: list[str] = []
    page_errors: list[str] = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context()
        page = context.new_page()
        page.on(
            "console",
            lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
        )
        page.on("pageerror", lambda err: page_errors.append(str(err)))

        ws_frames_sent = 0

        def on_ws(ws):
            nonlocal ws_frames_sent
            if "/_pyfront/rpc" in ws.url:
                ws.on("framesent", lambda _payload: _inc_ws())

        def _inc_ws() -> None:
            nonlocal ws_frames_sent
            ws_frames_sent += 1

        page.on("websocket", on_ws)

        # 1. Load Dashboard
        page.goto(f"{multipage_server_url}/", wait_until="domcontentloaded")
        _wait_ready(page)
        assert page.get_by_test_id("page-heading").text_content() == "Dashboard Overview"
        assert page.get_by_test_id("layout-mount-badge").text_content() == "Layout mounts: 1"
        assert page.get_by_test_id("metric-tasks").text_content() == "2"

        # 2. Switch Tabs & manipulate keyed `For` tasks entirely in client Python (0 WS calls)
        ws_before = ws_frames_sent
        page.get_by_test_id("dashboard-tabs-tab-tasks").click()
        page.get_by_test_id("new-task-input").fill("Ship Phase F")
        page.get_by_test_id("add-task-btn").click()
        page.wait_for_selector("[data-testid='task-title-t3']", timeout=5000)
        assert page.get_by_test_id("task-title-t3").text_content() == "Ship Phase F"
        assert page.get_by_test_id("metric-tasks").text_content() == "3"

        page.get_by_test_id("remove-task-t1").click()
        page.wait_for_function(
            "() => !document.querySelector('[data-testid=\"task-title-t1\"]')",
            timeout=5000,
        )
        assert page.get_by_test_id("metric-tasks").text_content() == "2"
        assert ws_frames_sent == ws_before

        # 3. ErrorBoundary catches click error & resets cleanly
        page.get_by_test_id("dashboard-tabs-tab-errors").click()
        page.get_by_test_id("trigger-crash-btn").click()
        page.wait_for_selector("[data-testid='error-boundary-fallback']", timeout=5000)
        assert "Simulated runtime exception" in (
            page.get_by_test_id("error-boundary-msg").text_content() or ""
        )
        page.get_by_test_id("error-boundary-reset").click()
        page.wait_for_selector("[data-testid='widget-healthy-msg']", timeout=5000)

        # 4. Route Guard redirects /settings -> /login?next=/settings, sign in enters /settings
        page.get_by_test_id("nav-settings").click()
        page.wait_for_selector("[data-testid='login-heading']", timeout=5000)
        assert "/login" in page.url
        page.get_by_test_id("login-submit-btn").click()
        page.wait_for_selector("[data-testid='settings-name-input']", timeout=5000)
        assert page.url.endswith("/settings")

        # 5. Settings Form + Switch + Checkbox + CPython backend RPC persistence
        page.get_by_test_id("settings-compact-switch").click()
        switch_el = page.get_by_test_id("settings-compact-switch")
        expect(switch_el).to_have_attribute("aria-checked", "true")
        page.get_by_test_id("settings-name-input").fill("PyFront Core Team")
        page.get_by_test_id("save-settings-btn").click()
        page.wait_for_selector("[data-testid='settings-saved-alert']", timeout=5000)
        assert "PyFront Core Team" in (
            page.get_by_test_id("settings-saved-alert").text_content() or ""
        )

        # 6. Users page: use_query loads table + Modal opens + validation + create_user + Escape
        page.get_by_test_id("nav-users").click()
        page.wait_for_selector("text=Ada Lovelace", timeout=8000)
        page.get_by_test_id("open-new-user-modal").click()
        page.wait_for_selector("[data-testid='new-user-modal']", timeout=5000)

        # Invalid submission fails client-side validation with zero RPC
        page.get_by_test_id("submit-new-user").click()
        page.wait_for_selector("text=Full name is required.", timeout=5000)

        # Valid submission creates user on CPython backend & invalidates/refetches table
        page.get_by_test_id("new-user-name").fill("Katherine Johnson")
        page.get_by_test_id("new-user-email").fill("kjohnson@pyfront.dev")
        page.get_by_test_id("new-user-role").select_option("Architect")
        page.get_by_test_id("submit-new-user").click()
        page.wait_for_selector("text=Katherine Johnson", timeout=8000)

        # Open modal again and verify Escape closes it
        page.get_by_test_id("open-new-user-modal").click()
        page.wait_for_selector("[data-testid='new-user-modal']", timeout=5000)
        page.keyboard.press("Escape")
        page.wait_for_function(
            "() => !document.querySelector('[data-testid=\"new-user-modal\"]')",
            timeout=5000,
        )

        # 7. Navigate to dynamic route /users/2 via Link & browser Back popstate
        page.get_by_test_id("nav-user-1").click()
        page.wait_for_selector("[data-testid='detail-user-name']", timeout=8000)
        assert page.get_by_test_id("param-badge").text_content() == "Route param user_id=1"
        assert "Ada Lovelace" in (page.get_by_test_id("detail-user-name").text_content() or "")

        page.go_back()
        page.wait_for_selector("text=Katherine Johnson", timeout=5000)
        # Persistent AppLayout stayed mounted across all intra-layout route changes!
        assert page.get_by_test_id("layout-mount-badge").text_content() == "Layout mounts: 1"

        # 8. Direct deep link to unknown route renders Python SPA 404
        page.goto(f"{multipage_server_url}/nonexistent/route", wait_until="domcontentloaded")
        _wait_ready(page)
        assert "404" in (page.get_by_test_id("not-found-heading").text_content() or "")

        assert console_errors == [], f"Unexpected console errors: {console_errors}"
        assert page_errors == [], f"Unexpected page errors: {page_errors}"
        browser.close()
