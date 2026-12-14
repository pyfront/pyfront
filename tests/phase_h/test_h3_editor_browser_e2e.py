"""Phase H3 Real-Browser E2E Tests: Playground & Vector Editor (Chromium, Edge, Pixel 7)."""

from __future__ import annotations

import importlib.util
import socket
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
def _serve_app(rel_path: str, mod_name: str, tmp_path: Path) -> Iterator[str]:
    src = Path(__file__).resolve().parents[2] / rel_path
    app_copy = tmp_path / f"{mod_name}.py"
    app_copy.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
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


def test_h3_graphics_playground_chromium_e2e(tmp_path: Path) -> None:
    if resolve_pyodide_dir() is None:
        pytest.skip("Pyodide runtime assets missing.")
    pw = pytest.importorskip("playwright.sync_api")

    with (
        _serve_app("examples/graphics-playground/app.py", "h3_pg_e2e", tmp_path) as base_url,
        pw.sync_playwright() as p,
    ):
        b = p.chromium.launch(headless=True)
        ctx = b.new_context(accept_downloads=True)
        page = ctx.new_page()
        errors: list[str] = []
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(str(e)))
        backend_reqs: list[str] = []
        ready_flag = False
        page.on(
            "request",
            lambda r: backend_reqs.append(r.url)
            if ready_flag and not r.url.startswith(("data:", "blob:"))
            else None,
        )

        page.goto(base_url, wait_until="domcontentloaded")
        page.wait_for_function(
            "() => window.__PYFRONT_RUNTIME__?.lifecycle === 'ready'",
            timeout=40000,
        )
        page.wait_for_selector("svg.pf-svg #pg-s-rect", timeout=15000)
        page.wait_for_selector("[data-testid='pg-canvas']", timeout=15000)
        ready_flag = True

        # 1. Canvas selection + drag + undo/redo + PNG export
        cbox = page.get_by_test_id("pg-canvas").bounding_box()
        assert cbox is not None
        page.mouse.move(cbox["x"] + 90, cbox["y"] + 80)
        page.mouse.down()
        page.mouse.move(cbox["x"] + 130, cbox["y"] + 110)
        page.mouse.up()
        page.wait_for_function(
            "() => document.querySelector('[data-testid=\"pg-status\"]')"
            "?.textContent.includes('CanvasSel=1')",
            timeout=5000,
        )
        page.wait_for_function(
            "() => document.querySelector('[data-testid=\"pg-status\"]')"
            "?.textContent.includes('Undo=1')",
            timeout=5000,
        )
        # Shift-click pg-c-circle to multi-select (240, 95)
        page.keyboard.down("Shift")
        page.mouse.click(cbox["x"] + 240, cbox["y"] + 95)
        page.keyboard.up("Shift")
        page.wait_for_function(
            "() => document.querySelector('[data-testid=\"pg-status\"]')"
            "?.textContent.includes('CanvasSel=2')",
            timeout=5000,
        )

        with page.expect_download() as dl_png:
            page.get_by_role("button", name="Export", exact=True).click()
        assert Path(dl_png.value.path()).read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"

        # 2. Switch to SVG surface -> surgical select + overlay handles + drag + resize + animate
        page.get_by_test_id("btn-focus-svg").click()
        page.evaluate("() => { window.__pgSvgRect = document.querySelector('#pg-s-rect'); }")
        sbox = page.locator("#pg-s-rect").bounding_box()
        assert sbox is not None
        # Drag SVG rect +40px right, +25px down
        page.mouse.move(sbox["x"] + 30, sbox["y"] + 30)
        page.mouse.down()
        page.mouse.move(sbox["x"] + 70, sbox["y"] + 55)
        page.mouse.up()
        page.wait_for_selector("svg.pf-svg [data-pf-handle='se']", timeout=5000)
        moved = page.evaluate(
            """() => ({
                sameRef: window.__pgSvgRect === document.querySelector('#pg-s-rect'),
                x: Number(document.querySelector('#pg-s-rect')?.getAttribute('x')),
            })"""
        )
        assert moved["sameRef"] is True and moved["x"] > 60

        # Drag SE resize handle +30px wider
        se_box = page.locator("svg.pf-svg [data-pf-handle='se']").bounding_box()
        assert se_box is not None
        page.mouse.move(se_box["x"] + se_box["width"] / 2, se_box["y"] + se_box["height"] / 2)
        page.mouse.down()
        page.mouse.move(se_box["x"] + 35, se_box["y"] + 25)
        page.mouse.up()
        page.wait_for_function(
            "() => Number(document.querySelector('#pg-s-rect')?.getAttribute('width')) > 140",
            timeout=5000,
        )

        # Marquee select all 3 foreground SVG shapes across SVG stage
        svg_box = page.get_by_test_id("pg-svg").bounding_box()
        assert svg_box is not None
        page.mouse.move(svg_box["x"] + 5, svg_box["y"] + 5)
        page.mouse.down()
        page.mouse.move(svg_box["x"] + 440, svg_box["y"] + 300)
        page.mouse.up()
        page.wait_for_function(
            "() => document.querySelector('[data-testid=\"pg-status\"]')"
            "?.textContent.includes('SVGSel=3')",
            timeout=5000,
        )

        # Animation playback runs in browser rAF without backend requests
        page.get_by_role("button", name="Animate Selected").click()
        page.wait_for_function(
            "() => document.querySelector('[data-testid=\"pg-status\"]')"
            "?.textContent.includes('Animation complete')",
            timeout=8000,
        )

        assert backend_reqs == []
        assert errors == []
        ctx.close()
        b.close()


def _run_vector_editor_flow(browser: Any, base_url: str, *, context_kwargs: dict[str, Any]) -> None:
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
    page.wait_for_selector("svg.pf-svg #ve-rect-1", timeout=15000)

    # Select ve-rect-1 -> style rose -> undo -> redo
    page.locator("#ve-rect-1").click()
    page.wait_for_selector("svg.pf-svg [data-pf-handle='rotate']", timeout=5000)
    page.get_by_role("button", name="Fill Rose").click()
    page.wait_for_function(
        "() => document.querySelector('#ve-rect-1')?.getAttribute('fill') === '#EC4899'",
        timeout=5000,
    )
    page.get_by_role("button", name="Undo").click()
    page.wait_for_function(
        "() => document.querySelector('#ve-rect-1')?.getAttribute('fill') === '#8B5CF6'",
        timeout=5000,
    )
    page.get_by_role("button", name="Redo").click()
    page.wait_for_function(
        "() => document.querySelector('#ve-rect-1')?.getAttribute('fill') === '#EC4899'",
        timeout=5000,
    )

    # Layer create & visibility toggle
    page.get_by_role("button", name="+ Layer").click()
    page.wait_for_function(
        "() => document.querySelector('[data-testid=\"ve-status\"]')"
        "?.textContent.includes('Layers=3')",
        timeout=5000,
    )
    page.get_by_role("button", name="Toggle Layer").click()
    page.wait_for_function(
        "() => document.querySelector('[data-testid=\"ve-status\"]')"
        "?.textContent.includes('visible=False')",
        timeout=5000,
    )

    # Create new shape via Circle Tool + Zoom 1.25x + Export SVG
    page.get_by_role("button", name="Circle Tool").click()
    svg_box = page.get_by_test_id("ve-svg").bounding_box()
    assert svg_box is not None
    page.mouse.click(
        svg_box["x"] + svg_box["width"] * 0.85,
        svg_box["y"] + svg_box["height"] * 0.25,
    )
    page.wait_for_function(
        "() => document.querySelectorAll('svg.pf-svg circle').length >= 2",
        timeout=5000,
    )
    page.get_by_role("button", name="Zoom 1.25x").click()
    with page.expect_download() as dl_svg:
        page.get_by_role("button", name="Export SVG").click()
    xml = Path(dl_svg.value.path()).read_text(encoding="utf-8")
    assert 'xmlns="http://www.w3.org/2000/svg"' in xml
    assert errors == []
    ctx.close()


def test_h3_vector_editor_chromium_e2e(tmp_path: Path) -> None:
    if resolve_pyodide_dir() is None:
        pytest.skip("Pyodide assets missing.")
    pw = pytest.importorskip("playwright.sync_api")
    with (
        _serve_app("examples/vector-editor/app.py", "h3_ve_cr", tmp_path) as base_url,
        pw.sync_playwright() as p,
    ):
        b = p.chromium.launch(headless=True)
        try:
            _run_vector_editor_flow(b, base_url, context_kwargs={})
        finally:
            b.close()


def test_h3_vector_editor_edge_and_mobile(tmp_path: Path) -> None:
    if resolve_pyodide_dir() is None:
        pytest.skip("Pyodide assets missing.")
    pw = pytest.importorskip("playwright.sync_api")
    with (
        _serve_app("examples/vector-editor/app.py", "h3_ve_mob", tmp_path) as base_url,
        pw.sync_playwright() as p,
    ):
        b = p.chromium.launch(headless=True)
        try:
            _run_vector_editor_flow(b, base_url, context_kwargs=dict(p.devices["Pixel 7"]))
        finally:
            b.close()
        if Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe").is_file():
            be = p.chromium.launch(channel="msedge", headless=True)
            try:
                _run_vector_editor_flow(be, base_url, context_kwargs={})
            finally:
                be.close()
