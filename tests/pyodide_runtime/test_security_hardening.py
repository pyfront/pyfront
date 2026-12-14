"""Security hardening tests: XSS safety, source isolation, and CSP enforcement."""

from __future__ import annotations

import socket
import threading
import time
from pathlib import Path

import httpx
import pytest
import uvicorn
from playwright.sync_api import sync_playwright
from starlette.testclient import TestClient

import pyfront as pf


def test_unreferenced_server_secret_file_never_served_to_browser(tmp_path: Path) -> None:
    (tmp_path / "server_db.py").write_text("DB_PASS = 'top-secret-999'\n", encoding="utf-8")
    client_py = tmp_path / "client.py"
    client_py.write_text("import pyfront as pf\ndef home(): return pf.Page(pf.Text('Safe'))\n")

    app = pf.App(runtime="pyodide", client_file=client_py)
    client = TestClient(app.asgi_app)
    bundle_text = client.get("/_pyfront/client/bundle.json").text
    assert "top-secret-999" not in bundle_text
    assert "server_db.py" not in bundle_text


@pytest.mark.browser
def test_xss_payloads_render_as_escaped_text_in_chromium(tmp_path: Path) -> None:
    client_py = tmp_path / "client.py"
    client_py.write_text(
        """
import pyfront as pf

def home():
    payload = pf.state(
        '<img src=x onerror="window.__XSS_FIRED__=true">'
        "<script>window.__XSS_FIRED__=true</script>"
    )
    return pf.Page(
        pf.Heading(payload, test_id="xss-heading"),
        pf.Text(payload, test_id="xss-text"),
        pf.Input(value=payload, error=payload, test_id="xss-input"),
    )
""",
        encoding="utf-8",
    )
    app = pf.App(
        title="<script>window.__XSS_FIRED__=true</script>",
        runtime="pyodide",
        client_file=client_py,
    )
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        port = int(s.getsockname()[1])

    server = uvicorn.Server(
        uvicorn.Config(app.asgi_app, host="127.0.0.1", port=port, log_level="warning")
    )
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
            page_errors: list[str] = []
            page.on("pageerror", lambda e: page_errors.append(str(e)))
            page.goto(base_url, wait_until="load")
            page.wait_for_function(
                "() => window.__PYFRONT_RUNTIME__?.lifecycle === 'ready'", timeout=60000
            )
            assert page.evaluate("() => window.__XSS_FIRED__ === undefined")
            assert "<img" in page.get_by_test_id("xss-text").inner_text()
            assert page_errors == []
            browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=5)
