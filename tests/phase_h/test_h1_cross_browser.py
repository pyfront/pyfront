"""Real cross-browser H1 Canvas tests (Chrome, Edge, Mobile Pixel 7, Headless Firefox)."""

from __future__ import annotations

import importlib.util
import json
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx
import pytest
import uvicorn

from pyfront.browser_runtime.assets import resolve_pyodide_dir

pytestmark = pytest.mark.browser


@contextmanager
def _serve_canvas_example(tmp_path: Path) -> Iterator[str]:
    # Copy example app to isolated tmp_path so single_file module resolves cleanly per run.
    ex_src = Path(__file__).resolve().parents[2] / "examples" / "canvas-drawing" / "app.py"
    app_copy = tmp_path / "canvas_studio_cb.py"
    app_copy.write_text(ex_src.read_text(encoding="utf-8"), encoding="utf-8")
    spec = importlib.util.spec_from_file_location("canvas_studio_cb_mod", app_copy)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["canvas_studio_cb_mod"] = mod
    spec.loader.exec_module(mod)

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        port = int(s.getsockname()[1])
    srv = uvicorn.Server(
        uvicorn.Config(mod.app.asgi_app, host="127.0.0.1", port=port, log_level="warning")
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
        sys.modules.pop("canvas_studio_cb_mod", None)


def _run_pw_canvas_flow(browser: Any, base_url: str, *, context_kwargs: dict[str, Any]) -> None:
    ctx = browser.new_context(accept_downloads=True, **context_kwargs)
    page = ctx.new_page()
    errors: list[str] = []
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(base_url, wait_until="domcontentloaded")
    page.wait_for_function(
        "() => window.__PYFRONT_RUNTIME__?.lifecycle === 'ready'",
        timeout=40000,
    )
    # Wait for lazy canvas.js draw & inspect actual drawn pixel inside gradient rect
    page.wait_for_function(
        """() => {
            const c = document.querySelector('[data-testid="h1-drawing-canvas"]');
            if (!c || c.width < 760) return false;
            const dpr = window.devicePixelRatio || 1;
            const ctx2 = c.getContext('2d');
            const px = ctx2.getImageData(Math.round(50 * dpr), Math.round(50 * dpr), 1, 1).data;
            return px[0] > 80 && px[2] > 100;
        }""",
        timeout=15000,
    )
    box = page.get_by_test_id("h1-drawing-canvas").bounding_box()
    assert box is not None
    # Click gradient rect -> updates status
    page.mouse.click(box["x"] + 60, box["y"] + 60)
    page.wait_for_function(
        "() => document.body.innerText.includes('Selected Gradient Card')",
        timeout=5000,
    )
    # Freehand drag stroke in open area
    page.mouse.move(box["x"] + 320, box["y"] + 200)
    page.mouse.down()
    page.mouse.move(box["x"] + 380, box["y"] + 260)
    page.mouse.up()
    page.wait_for_function(
        "() => document.body.innerText.includes('Items=1')",
        timeout=5000,
    )
    # Export PNG download check
    with page.expect_download() as dl_info:
        page.get_by_role("button", name="Export PNG").click()
    assert Path(dl_info.value.path()).read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    assert errors == []
    ctx.close()


def test_h1_canvas_microsoft_edge(tmp_path: Path) -> None:
    if resolve_pyodide_dir() is None:
        pytest.skip("Pyodide assets missing.")
    if not Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe").is_file():
        pytest.skip("Microsoft Edge not installed.")
    pw = pytest.importorskip("playwright.sync_api")

    with _serve_canvas_example(tmp_path) as base_url, pw.sync_playwright() as p:
        b = p.chromium.launch(channel="msedge", headless=True)
        try:
            _run_pw_canvas_flow(b, base_url, context_kwargs={})
        finally:
            b.close()


def test_h1_canvas_google_chrome(tmp_path: Path) -> None:
    if resolve_pyodide_dir() is None:
        pytest.skip("Pyodide assets missing.")
    if not Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe").is_file():
        pytest.skip("Google Chrome not installed.")
    pw = pytest.importorskip("playwright.sync_api")

    with _serve_canvas_example(tmp_path) as base_url, pw.sync_playwright() as p:
        b = p.chromium.launch(channel="chrome", headless=True)
        try:
            _run_pw_canvas_flow(b, base_url, context_kwargs={})
        finally:
            b.close()


def test_h1_canvas_mobile_pixel7(tmp_path: Path) -> None:
    if resolve_pyodide_dir() is None:
        pytest.skip("Pyodide assets missing.")
    pw = pytest.importorskip("playwright.sync_api")

    with _serve_canvas_example(tmp_path) as base_url, pw.sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        try:
            dev = dict(p.devices["Pixel 7"])
            _run_pw_canvas_flow(b, base_url, context_kwargs=dev)
        finally:
            b.close()


class _MarionetteClient:
    def __init__(self, port: int) -> None:
        self._sock = socket.create_connection(("127.0.0.1", port), timeout=30.0)
        self._msg_id = 0
        self._recv()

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
        self._sock.sendall(f"{len(frame)}:".encode("ascii") + frame)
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


def test_h1_canvas_firefox_headless(tmp_path: Path) -> None:
    if resolve_pyodide_dir() is None:
        pytest.skip("Pyodide assets missing.")
    ff_exe = Path(r"C:\Program Files\Mozilla Firefox\firefox.exe")
    if not ff_exe.is_file():
        pytest.skip("Firefox not installed.")

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        m_port = int(s.getsockname()[1])

    prof_dir = tmp_path / "ff_prof"
    prof_dir.mkdir()
    (prof_dir / "user.js").write_text(f'user_pref("marionette.port", {m_port});\n')

    with _serve_canvas_example(tmp_path) as base_url:
        proc = subprocess.Popen(
            [str(ff_exe), "--headless", "--marionette", "--no-remote", "-profile", str(prof_dir)],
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
            assert client is not None
            client.call("WebDriver:NewSession", {})
            client.call("WebDriver:Navigate", {"url": base_url})

            wait_end = time.monotonic() + 45.0
            ready = False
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
                time.sleep(0.25)
            assert ready

            # Verify Canvas DOM, non-zero drawn gradient pixel, and PNG data URL export
            end_px = time.monotonic() + 10.0
            ok_px = False
            while time.monotonic() < end_px:
                r = client.call(
                    "WebDriver:ExecuteScript",
                    {
                        "script": (
                            "const c = document.querySelector("
                            "'[data-testid=\"h1-drawing-canvas\"]');"
                            "if (!c) return false;"
                            "const px = c.getContext('2d').getImageData(50, 50, 1, 1).data;"
                            "return px[0] > 80 && px[2] > 100 && "
                            "c.toDataURL('image/png').startsWith('data:image/png;base64,');"
                        ),
                        "args": [],
                    },
                )
                if r.get("value") is True:
                    ok_px = True
                    break
                time.sleep(0.2)
            assert ok_px
            client.call("WebDriver:DeleteSession", {})
        finally:
            if client is not None:
                client.close()
            proc.terminate()
            proc.wait(timeout=10)
