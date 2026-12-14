"""Real cross-browser H2 SVG tests (Chrome, Edge, Mobile Pixel 7, Headless Firefox) + Gallery."""

from __future__ import annotations

import importlib.util
import json
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Any

import httpx
import pytest
import uvicorn

from pyfront.browser_runtime.assets import resolve_pyodide_dir

pytestmark = pytest.mark.browser


@contextmanager
def _serve_example(rel_path: str, mod_name: str, tmp_path: Path) -> Iterator[str]:
    ex_src = Path(__file__).resolve().parents[2] / rel_path
    app_copy = tmp_path / f"{mod_name}.py"
    app_copy.write_text(ex_src.read_text(encoding="utf-8"), encoding="utf-8")
    spec = importlib.util.spec_from_file_location(mod_name, app_copy)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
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
        sys.modules.pop(mod_name, None)


def _run_studio_pw_flow(browser: Any, base_url: str, *, context_kwargs: dict[str, Any]) -> None:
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
    page.wait_for_selector("svg.pf-svg #hero-card", timeout=15000)

    ns = page.evaluate(
        """() => ({
            svgNs: document.querySelector('svg.pf-svg')?.namespaceURI,
            rectNs: document.querySelector('#hero-card')?.namespaceURI,
            w: document.querySelector('svg.pf-svg')?.getBoundingClientRect().width,
        })"""
    )
    assert ns["svgNs"] == "http://www.w3.org/2000/svg"
    assert ns["rectNs"] == "http://www.w3.org/2000/svg"
    assert ns["w"] > 100

    # Click Gradient Hero Card away from center hero-orb overlay
    page.locator("#hero-card").click(position={"x": 12, "y": 12})
    page.wait_for_function(
        "() => document.body.innerText.includes('Selected Gradient Hero Card')",
        timeout=5000,
    )

    # Rotate hero group and verify surgical transform attribute update
    page.get_by_role("button", name="Rotate +15").click()
    page.wait_for_function(
        "() => (document.querySelector('#studio-hero-group')?.getAttribute('transform') || '')"
        ".includes('rotate(15)')",
        timeout=5000,
    )

    # Select Rect Tool, click stage background to insert new SVG rect element
    page.get_by_role("button", name="Rect Tool").click()
    box = page.locator("svg.pf-svg").bounding_box()
    assert box is not None
    page.mouse.click(box["x"] + box["width"] * 0.75, box["y"] + box["height"] * 0.8)
    page.wait_for_selector("svg.pf-svg #user-shape-1", timeout=5000)
    page.wait_for_function(
        "() => document.body.innerText.includes('Added=1')",
        timeout=5000,
    )

    # Export SVG file
    with page.expect_download() as dl_svg:
        page.get_by_role("button", name="Export SVG").click()
    xml = Path(dl_svg.value.path()).read_text(encoding="utf-8")
    assert xml.startswith("<svg ") and 'id="user-shape-1"' in xml

    # Export PNG file
    with page.expect_download() as dl_png:
        page.get_by_role("button", name="Export PNG").click()
    assert Path(dl_png.value.path()).read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"

    assert errors == []
    ctx.close()


def test_h2_svg_gallery_e2e(tmp_path: Path) -> None:
    if resolve_pyodide_dir() is None:
        pytest.skip("Pyodide assets missing.")
    pw = pytest.importorskip("playwright.sync_api")

    with (
        _serve_example("examples/svg-gallery/app.py", "h2_gallery_mod", tmp_path) as base_url,
        pw.sync_playwright() as p,
    ):
            b = p.chromium.launch(headless=True)
            ctx = b.new_context(accept_downloads=True)
            page = ctx.new_page()
            errors: list[str] = []
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(base_url, wait_until="domcontentloaded")
            try:
                page.wait_for_function(
                    "() => window.__PYFRONT_RUNTIME__?.lifecycle === 'ready'",
                    timeout=40000,
                )
            except Exception:
                rt = page.evaluate("() => window.__PYFRONT_RUNTIME__")
                body = page.evaluate("() => document.body.innerText")
                raise AssertionError(
                    f"Gallery failed ready: rt={rt}, errors={errors}, body={body!r}"
                ) from None
            page.wait_for_selector("svg.pf-svg #gal-centerpiece", timeout=15000)

            # Switch palette -> verifies reactive <stop> attribute update inside <defs>
            page.get_by_role("button", name="Emerald Neon").click()
            page.wait_for_function(
                "() => document.querySelector('#gal-grad stop')"
                "?.getAttribute('stop-color') === '#10B981'",
                timeout=5000,
            )
            page.get_by_role("button", name="Rotate +30").click()
            page.wait_for_function(
                "() => document.body.innerText.includes('Angle=30deg')",
                timeout=5000,
            )
            with page.expect_download() as dl_svg:
                page.get_by_role("button", name="Export SVG").click()
            assert 'xmlns="http://www.w3.org/2000/svg"' in Path(dl_svg.value.path()).read_text(
                encoding="utf-8"
            )
            assert errors == []
            ctx.close()
            b.close()


def test_h2_svg_microsoft_edge(tmp_path: Path) -> None:
    if resolve_pyodide_dir() is None:
        pytest.skip("Pyodide assets missing.")
    if not Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe").is_file():
        pytest.skip("Microsoft Edge not installed.")
    pw = pytest.importorskip("playwright.sync_api")

    with (
        _serve_example("examples/svg-design-studio/app.py", "h2_edge_mod", tmp_path) as base_url,
        pw.sync_playwright() as p,
    ):
            b = p.chromium.launch(channel="msedge", headless=True)
            try:
                _run_studio_pw_flow(b, base_url, context_kwargs={})
            finally:
                b.close()


def test_h2_svg_google_chrome(tmp_path: Path) -> None:
    if resolve_pyodide_dir() is None:
        pytest.skip("Pyodide assets missing.")
    if not Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe").is_file():
        pytest.skip("Google Chrome not installed.")
    pw = pytest.importorskip("playwright.sync_api")

    with (
        _serve_example("examples/svg-design-studio/app.py", "h2_chrome_mod", tmp_path) as base_url,
        pw.sync_playwright() as p,
    ):
            b = p.chromium.launch(channel="chrome", headless=True)
            try:
                _run_studio_pw_flow(b, base_url, context_kwargs={})
            finally:
                b.close()


def test_h2_svg_mobile_pixel7(tmp_path: Path) -> None:
    if resolve_pyodide_dir() is None:
        pytest.skip("Pyodide assets missing.")
    pw = pytest.importorskip("playwright.sync_api")

    with (
        _serve_example("examples/svg-design-studio/app.py", "h2_px7_mod", tmp_path) as base_url,
        pw.sync_playwright() as p,
    ):
            b = p.chromium.launch(headless=True)
            try:
                _run_studio_pw_flow(b, base_url, context_kwargs=dict(p.devices["Pixel 7"]))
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


def test_h2_svg_firefox_headless(tmp_path: Path) -> None:
    if resolve_pyodide_dir() is None:
        pytest.skip("Pyodide assets missing.")
    ff_exe = Path(r"C:\Program Files\Mozilla Firefox\firefox.exe")
    if not ff_exe.is_file():
        pytest.skip("Firefox not installed.")

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        m_port = int(s.getsockname()[1])

    prof_dir = tmp_path / "ff_prof_h2"
    prof_dir.mkdir()
    (prof_dir / "user.js").write_text(f'user_pref("marionette.port", {m_port});\n')

    with _serve_example("examples/svg-design-studio/app.py", "h2_ff_mod", tmp_path) as base_url:
        proc = subprocess.Popen(
            [str(ff_exe), "--headless", "--marionette", "--profile", str(prof_dir), "about:blank"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            deadline = time.monotonic() + 20.0
            client: _MarionetteClient | None = None
            while time.monotonic() < deadline:
                try:
                    client = _MarionetteClient(m_port)
                    break
                except OSError:
                    time.sleep(0.25)
            assert client is not None
            try:
                client.call("WebDriver:NewSession", {"capabilities": {}})
                client.call("WebDriver:Navigate", {"url": base_url})

                ready_deadline = time.monotonic() + 45.0
                ready = False
                while time.monotonic() < ready_deadline:
                    res = client.call(
                        "WebDriver:ExecuteScript",
                        {
                            "script": (
                                "return window.__PYFRONT_RUNTIME__?.lifecycle === 'ready' "
                                "&& Boolean(document.querySelector('svg.pf-svg #hero-card'));"
                            ),
                            "args": [],
                        },
                    )
                    if res.get("value") is True:
                        ready = True
                        break
                    time.sleep(0.25)
                assert ready

                ns_res = client.call(
                    "WebDriver:ExecuteScript",
                    {
                        "script": """
                            const svg = document.querySelector('svg.pf-svg');
                            const card = document.querySelector('#hero-card');
                            return {
                                svgNs: svg?.namespaceURI,
                                cardNs: card?.namespaceURI,
                                width: svg?.getBoundingClientRect().width || 0
                            };
                        """,
                        "args": [],
                    },
                )
                assert ns_res["value"]["svgNs"] == "http://www.w3.org/2000/svg"
                assert ns_res["value"]["cardNs"] == "http://www.w3.org/2000/svg"
                assert ns_res["value"]["width"] > 100

                # Click Rotate +15 button and verify reactive SVG transform update in Firefox
                client.call(
                    "WebDriver:ExecuteScript",
                    {
                        "script": """
                            const btns = Array.from(document.querySelectorAll('button'));
                            const rotBtn = btns.find(b => b.textContent.includes('Rotate +15'));
                            rotBtn?.click();
                        """,
                        "args": [],
                    },
                )
                rot_deadline = time.monotonic() + 8.0
                rotated = False
                while time.monotonic() < rot_deadline:
                    chk = client.call(
                        "WebDriver:ExecuteScript",
                        {
                            "script": (
                                "return (document.querySelector('#studio-hero-group')"
                                "?.getAttribute('transform') || '').includes('rotate(15)');"
                            ),
                            "args": [],
                        },
                    )
                    if chk.get("value") is True:
                        rotated = True
                        break
                    time.sleep(0.1)
                assert rotated
            finally:
                with suppress(Exception):
                    client.call("WebDriver:DeleteSession")
                client.close()
        finally:
            proc.terminate()
            proc.wait(timeout=10)
