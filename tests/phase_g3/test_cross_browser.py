"""Real local cross-browser and mobile-emulation tests for PyFront Pyodide 314.0.8 runtime.

Each browser target checks whether its browser binary is installed locally and skips
cleanly when absent, keeping CI portable while exercising real installed browsers.
"""

from __future__ import annotations

import json
import socket
import subprocess
import tempfile
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx
import pytest
import uvicorn

import pyfront as pf
from pyfront.browser_runtime.assets import resolve_pyodide_dir

pytestmark = pytest.mark.browser


def _build_demo_app() -> pf.App:
    app = pf.App(title="PyFront Cross-Browser Check")

    @app.server
    async def server_echo(text: str) -> dict[str, str]:
        return {"echo": text.upper()}

    @app.page("/")
    def home():
        count = pf.state(0)
        srv_out = pf.state("none")

        async def call_srv():
            res = await pf.rpc("server_echo", f"clicks-{count.value}")
            srv_out.set(res["echo"])

        return pf.Page(
            pf.Column(
                pf.Heading("Cross Browser"),
                pf.Text(lambda: f"Count={count.value}", test_id="cb-count"),
                pf.Button(
                    "Increment",
                    test_id="cb-inc",
                    on_click=lambda: count.set(count.value + 1),
                ),
                pf.Button("Call Server", test_id="cb-rpc", on_click=call_srv),
                pf.Text(lambda: srv_out.value, test_id="cb-srv"),
            )
        )

    return app


@contextmanager
def _serve(app: pf.App) -> Iterator[str]:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        port = int(s.getsockname()[1])
    srv = uvicorn.Server(
        uvicorn.Config(app.asgi_app, host="127.0.0.1", port=port, log_level="warning")
    )
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        try:
            if httpx.get(f"{base}/_pyfront/health", timeout=0.5).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.05)
    try:
        yield base
    finally:
        srv.should_exit = True
        t.join(timeout=5)


def _run_playwright_flow(browser: Any, base_url: str, *, context_kwargs: dict[str, Any]) -> str:
    ctx = browser.new_context(**context_kwargs)
    page = ctx.new_page()
    errors: list[str] = []
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(base_url, wait_until="domcontentloaded")
    page.wait_for_function(
        "() => window.__PYFRONT_RUNTIME__?.lifecycle === 'ready'",
        timeout=40000,
    )
    ua = str(page.evaluate("() => navigator.userAgent"))
    page.get_by_test_id("cb-inc").click()
    page.wait_for_function(
        "() => document.querySelector('[data-testid=\"cb-count\"]')?.textContent === 'Count=1'",
        timeout=5000,
    )
    page.get_by_test_id("cb-rpc").click()
    page.wait_for_function(
        "() => document.querySelector('[data-testid=\"cb-srv\"]')?.textContent === 'CLICKS-1'",
        timeout=10000,
    )
    assert errors == []
    ctx.close()
    return ua


def test_microsoft_edge_e2e() -> None:
    if resolve_pyodide_dir() is None:
        pytest.skip("Pyodide runtime assets missing.")
    if not Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe").is_file():
        pytest.skip("Microsoft Edge executable not installed.")
    pw = pytest.importorskip("playwright.sync_api")

    with _serve(_build_demo_app()) as base_url, pw.sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=True)
        try:
            ua = _run_playwright_flow(browser, base_url, context_kwargs={})
            assert "Edg/" in ua
        finally:
            browser.close()


def test_google_chrome_e2e() -> None:
    if resolve_pyodide_dir() is None:
        pytest.skip("Pyodide runtime assets missing.")
    if not Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe").is_file():
        pytest.skip("Google Chrome executable not installed.")
    pw = pytest.importorskip("playwright.sync_api")

    with _serve(_build_demo_app()) as base_url, pw.sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        try:
            ua = _run_playwright_flow(browser, base_url, context_kwargs={})
            assert "Chrome/" in ua
        finally:
            browser.close()


def test_mobile_pixel7_emulation_e2e() -> None:
    if resolve_pyodide_dir() is None:
        pytest.skip("Pyodide runtime assets missing.")
    pw = pytest.importorskip("playwright.sync_api")

    with _serve(_build_demo_app()) as base_url, pw.sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            dev = dict(p.devices["Pixel 7"])
            ua = _run_playwright_flow(browser, base_url, context_kwargs=dev)
            assert "Android" in ua or "Mobile" in ua
        finally:
            browser.close()


class _MarionetteClient:
    """Minimal pure-stdlib Firefox Marionette TCP client (length-prefixed JSON)."""

    def __init__(self, port: int) -> None:
        self._sock = socket.create_connection(("127.0.0.1", port), timeout=30.0)
        self._msg_id = 0
        self._recv()  # initial handshake

    def _recv(self) -> Any:
        buf = bytearray()
        while b":" not in buf:
            chunk = self._sock.recv(1)
            if not chunk:
                raise ConnectionError("Marionette socket closed")
            buf.extend(chunk)
        colon = buf.index(b":")
        length = int(buf[:colon].decode("ascii"))
        payload = bytearray()
        while len(payload) < length:
            chunk = self._sock.recv(length - len(payload))
            if not chunk:
                raise ConnectionError("Marionette truncated frame")
            payload.extend(chunk)
        return json.loads(payload.decode("utf-8"))

    def call(self, method: str, params: dict[str, Any] | None = None) -> Any:
        self._msg_id += 1
        frame = json.dumps([0, self._msg_id, method, params or {}]).encode("utf-8")
        wire = f"{len(frame)}:".encode("ascii") + frame
        self._sock.sendall(wire)
        while True:
            resp = self._recv()
            if (
                isinstance(resp, list)
                and len(resp) >= 4
                and resp[0] == 1
                and resp[1] == self._msg_id
            ):
                if resp[2] is not None:
                    raise RuntimeError(f"Marionette error {method}: {resp[2]}")
                return resp[3]

    def close(self) -> None:
        self._sock.close()


def test_mozilla_firefox_headless_marionette_e2e() -> None:
    if resolve_pyodide_dir() is None:
        pytest.skip("Pyodide runtime assets missing.")
    ff_exe = Path(r"C:\Program Files\Mozilla Firefox\firefox.exe")
    if not ff_exe.is_file():
        pytest.skip("Mozilla Firefox executable not installed.")

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        m_port = int(s.getsockname()[1])

    with tempfile.TemporaryDirectory() as prof_dir, _serve(_build_demo_app()) as base_url:
        Path(prof_dir, "user.js").write_text(
            f'user_pref("marionette.port", {m_port});\n',
            encoding="utf-8",
        )
        proc = subprocess.Popen(
            [str(ff_exe), "--headless", "--marionette", "--no-remote", "-profile", prof_dir],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        client: _MarionetteClient | None = None
        try:
            deadline = time.monotonic() + 20.0
            while time.monotonic() < deadline:
                try:
                    client = _MarionetteClient(m_port)
                    break
                except OSError:
                    time.sleep(0.2)
            assert client is not None, "Firefox Marionette did not open port"
            client.call("WebDriver:NewSession", {})
            client.call("WebDriver:Navigate", {"url": base_url})

            ready = False
            wait_end = time.monotonic() + 45.0
            while time.monotonic() < wait_end:
                st = client.call(
                    "WebDriver:ExecuteScript",
                    {
                        "script": "return window.__PYFRONT_RUNTIME__?.lifecycle || null;",
                        "args": [],
                    },
                )
                if st.get("value") == "ready":
                    ready = True
                    break
                if st.get("value") == "failed":
                    diag = client.call(
                        "WebDriver:ExecuteScript",
                        {
                            "script": "return window.__PYFRONT_RUNTIME__?.diagnostics();",
                            "args": [],
                        },
                    )
                    raise AssertionError(f"Firefox runtime failed: {diag}")
                time.sleep(0.25)
            assert ready, "Firefox did not reach lifecycle === 'ready'"

            client.call(
                "WebDriver:ExecuteScript",
                {
                    "script": "document.querySelector('[data-testid=\"cb-inc\"]').click();",
                    "args": [],
                },
            )
            time.sleep(0.25)
            cnt_res = client.call(
                "WebDriver:ExecuteScript",
                {
                    "script": (
                        "return document.querySelector('[data-testid=\"cb-count\"]')?.textContent;"
                    ),
                    "args": [],
                },
            )
            assert cnt_res["value"] == "Count=1"

            client.call(
                "WebDriver:ExecuteScript",
                {
                    "script": "document.querySelector('[data-testid=\"cb-rpc\"]').click();",
                    "args": [],
                },
            )
            srv_end = time.monotonic() + 10.0
            srv_val = None
            while time.monotonic() < srv_end:
                r = client.call(
                    "WebDriver:ExecuteScript",
                    {
                        "script": (
                            "return document.querySelector('[data-testid=\"cb-srv\"]')"
                            "?.textContent;"
                        ),
                        "args": [],
                    },
                )
                if r.get("value") == "CLICKS-1":
                    srv_val = r["value"]
                    break
                time.sleep(0.15)
            assert srv_val == "CLICKS-1"
            client.call("WebDriver:DeleteSession", {})
        finally:
            if client is not None:
                client.close()
            proc.terminate()
            proc.wait(timeout=10)
