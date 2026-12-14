"""Phase H1 tests: Canvas 2D object model, hit testing, reactive layers, and Chromium E2E."""

from __future__ import annotations

import socket
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path as FsPath
from typing import Any

import httpx
import pytest
import uvicorn

import pyfront as pf
from pyfront.browser_runtime.assets import resolve_pyodide_dir
from pyfront.browser_runtime.client.vdom import RuntimeRenderer
from pyfront.graphics import (
    BulkRects,
    Canvas,
    Circle,
    Ellipse,
    Group,
    Line,
    LinearGradient,
    Path,
    Polygon,
    Rect,
    Shadow,
    Transform,
    display,
)


@contextmanager
def _running_asgi(asgi_app: Any) -> Iterator[str]:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        port = int(s.getsockname()[1])
    srv = uvicorn.Server(uvicorn.Config(asgi_app, host="127.0.0.1", port=port, log_level="warning"))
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


def test_transform_invert_and_shape_hit_testing() -> None:
    tr = Transform(tx=100, ty=50, rotation=90, scale_x=2.0, scale_y=1.0)
    wx, wy = tr.apply_point(10, 0)
    lx, ly = tr.invert_point(wx, wy)
    assert abs(lx - 10.0) < 1e-6
    assert abs(ly - 0.0) < 1e-6

    r = Rect(10, 20, 100, 50, radius=8, fill="#8B5CF6")
    c = Circle(200, 150, 40, fill="#22C55E")
    el = Ellipse(300, 150, 60, 25, fill="#38BDF8")
    ln = Line(0, 0, 100, 0, stroke_width=4)
    poly = Polygon([(400, 20), (460, 20), (430, 80)], fill="#F59E0B")
    grp = Group(Rect(0, 0, 20, 20, fill="#fff"), tx=500, ty=100, rotation=45)

    assert r.hit_test(50, 40) is r
    assert r.hit_test(5, 40) is None
    assert c.hit_test(220, 160) is c
    assert c.hit_test(245, 195) is None
    assert el.hit_test(350, 150) is el
    assert el.hit_test(300, 180) is None
    assert ln.hit_test(50, 2) is ln
    assert poly.hit_test(430, 40) is poly
    assert poly.hit_test(405, 75) is None
    assert grp.hit_test(500, 110) is not None


def test_reactive_layer_isolation_pointer_events_and_cleanup() -> None:
    show_canvas = pf.state(True)
    x_pos = pf.state(20)
    events_log: list[str] = []

    canvas = Canvas(width=600, height=400, background="#181820")
    static_bg = canvas.layer("default")
    assert static_bg is not None
    static_bg.add(Rect(0, 0, 600, 400, fill="#111827"))

    fg = canvas.add_layer("foreground")
    box = Rect(
        x=lambda: x_pos.value,
        y=50,
        width=80,
        height=60,
        fill=LinearGradient(0, 0, 80, 60),
        shadow=Shadow(),
        on_pointer_enter=lambda ev: events_log.append(f"enter:{ev.target.id}"),
        on_pointer_leave=lambda ev: events_log.append(f"leave:{ev.target.id}"),
        on_click=lambda ev: events_log.append(f"click:{int(ev.x)},{int(ev.y)}"),
    )
    fg.add(box)

    p = Path(stroke="#fff", stroke_width=2).move_to(10, 10).bezier_to(20, 40, 60, 40, 80, 10)
    fg.add(p)
    fg.add(BulkRects([(1, 1, 5, 5, 0), (10, 10, 5, 5, 1)]))

    batches: list[list[dict[str, Any]]] = []
    renderer = RuntimeRenderer(emit_batch=batches.append)
    renderer.mount(
        pf.Page(
            pf.Dynamic(
                lambda: display(canvas) if show_canvas.value else pf.Text("Gone"),
                key_fn=lambda: show_canvas.value,
            )
        )
    )
    assert len(renderer._canvas_targets) == 1
    cid = next(iter(renderer._canvas_targets))

    # Mutate reactive `x_pos` in foreground -> ONLY foreground layer serialized dirty=True
    batches.clear()
    with renderer._flush_guard():
        x_pos.set(120)
    assert len(batches) == 1
    render_op = batches[0][0]
    assert render_op["op"] == "canvas_render"
    layers_payload = render_op["scene"]["layers"]
    assert layers_payload[0]["dirty"] is False
    assert "commands" not in layers_payload[0]
    assert layers_payload[1]["dirty"] is True
    assert layers_payload[1]["commands"][0]["x"] == 120.0

    # Hit testing & hover enter/leave/click events
    renderer.dispatch_canvas_event(cid, {"name": "pointermove", "x": 140, "y": 70})
    renderer.dispatch_canvas_event(cid, {"name": "click", "x": 140, "y": 70})
    renderer.dispatch_canvas_event(cid, {"name": "pointermove", "x": 10, "y": 10})
    assert events_log == [f"enter:{box.id}", "click:140,70", f"leave:{box.id}"]

    # Unmount disposes canvas target tracking
    with renderer._flush_guard():
        show_canvas.set(False)
    assert renderer._canvas_targets == {}


@pytest.mark.browser
def test_h1_canvas_drawing_pixels_events_export_and_bulk_e2e(tmp_path: FsPath) -> None:
    if resolve_pyodide_dir() is None:
        pytest.skip("Self-hosted Pyodide runtime assets missing.")
    pw = pytest.importorskip("playwright.sync_api")

    import importlib.util
    import sys

    app_file = tmp_path / "h1_studio.py"
    app_file.write_text(
        '''from typing import Any
import pyfront as pf
from pyfront.graphics import BulkRects, Circle, Polyline, Rect, Text

app = pf.App(title="H1 Canvas Studio", debug=True)


@app.page("/")
def home():
    radius = pf.state(40)
    hovered = pf.state("none")
    strokes_count = pf.state(0)
    export_info = pf.state("")
    drawing = {"active": False, "pts": []}

    canvas = pf.Canvas(
        width=400,
        height=260,
        background="#181820",
        test_id="studio-canvas",
    )
    canvas.add(
        Rect(
            20,
            20,
            110,
            70,
            radius=12,
            fill="#8B5CF6",
            on_pointer_enter=lambda _ev: hovered.set("rect"),
            on_pointer_leave=lambda _ev: hovered.set("none"),
        ),
        Circle(
            230,
            120,
            radius=lambda: radius.value,
            fill="#22C55E",
            on_click=lambda _ev: radius.set(radius.value + 10),
        ),
        Text("PyFront 2D", 20, 220, font_size=22, color="#FFFFFF"),
    )
    bulk_layer = canvas.add_layer("bulk")
    bulk_layer.add(
        BulkRects([(260 + (i % 20) * 5, 20 + (i // 20) * 4, 3, 3, i % 4) for i in range(400)])
    )
    stroke_layer = canvas.add_layer("strokes", cache=False)

    def _down(ev: Any) -> None:
        if ev.target is None:
            drawing["active"] = True
            drawing["pts"] = [(ev.x, ev.y)]

    def _move(ev: Any) -> None:
        if drawing["active"]:
            drawing["pts"].append((ev.x, ev.y))

    def _up(ev: Any) -> None:
        if drawing["active"]:
            drawing["active"] = False
            drawing["pts"].append((ev.x, ev.y))
            stroke_layer.add(Polyline(list(drawing["pts"]), stroke="#F59E0B", stroke_width=3))
            strokes_count.set(strokes_count.value + 1)

    canvas.on_pointer_down(_down)
    canvas.on_pointer_move(_move)
    canvas.on_pointer_up(_up)

    async def _check_data_url() -> None:
        url = await canvas.to_data_url()
        export_info.set(f"png={url.startswith('data:image/png;base64,')};len={len(url)}")

    async def _download_png() -> None:
        await canvas.export_png("studio.png")

    return pf.Page(
        pf.Column(
            pf.Heading("H1 Canvas Demo"),
            pf.Card(canvas),
            pf.Text(
                lambda: f"hover={hovered.value};r={radius.value};s={strokes_count.value}",
                test_id="c-stat",
            ),
            pf.Text(lambda: export_info.value, test_id="c-exp"),
            pf.Row(
                pf.Button("Inspect PNG URL", test_id="btn-url", on_click=_check_data_url),
                pf.Button("Export PNG", test_id="btn-dl-png", on_click=_download_png),
            ),
        )
    )
''',
        encoding="utf-8",
    )
    spec = importlib.util.spec_from_file_location("h1_studio_app", app_file)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["h1_studio_app"] = mod
    spec.loader.exec_module(mod)
    app = mod.app

    try:
        with _running_asgi(app.asgi_app) as base_url, pw.sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            ctx = browser.new_context(accept_downloads=True)
            page = ctx.new_page()
            console_errors: list[str] = []
            page.on(
                "console",
                lambda m: console_errors.append(m.text) if m.type == "error" else None,
            )

            page.goto(base_url, wait_until="domcontentloaded")
            page.wait_for_function(
                "() => window.__PYFRONT_RUNTIME__?.lifecycle === 'ready'",
                timeout=35000,
            )
            page.wait_for_function(
                """() => {
                    const c = document.querySelector('[data-testid="studio-canvas"]');
                    if (!c) return false;
                    const ctx2 = c.getContext('2d');
                    const px = ctx2.getImageData(60, 50, 1, 1).data;
                    return px[0] > 100 && px[2] > 200;
                }""",
                timeout=10000,
            )

            reqs: list[str] = []
            page.on("request", lambda r: reqs.append(r.url))

            box = page.get_by_test_id("studio-canvas").bounding_box()
            assert box is not None
            page.mouse.move(box["x"] + 60, box["y"] + 50)
            page.wait_for_function(
                "() => (document.querySelector('[data-testid=\"c-stat\"]')"
                "?.textContent || '').includes('hover=rect')",
                timeout=5000,
            )
            page.mouse.click(box["x"] + 230, box["y"] + 120)
            page.wait_for_function(
                "() => (document.querySelector('[data-testid=\"c-stat\"]')"
                "?.textContent || '').includes('r=50')",
                timeout=5000,
            )
            page.mouse.move(box["x"] + 320, box["y"] + 210)
            page.mouse.down()
            page.mouse.move(box["x"] + 360, box["y"] + 230)
            page.mouse.up()
            page.wait_for_function(
                "() => (document.querySelector('[data-testid=\"c-stat\"]')"
                "?.textContent || '').includes('s=1')",
                timeout=5000,
            )
            assert reqs == []

            page.get_by_test_id("btn-url").click()
            page.wait_for_function(
                "() => (document.querySelector('[data-testid=\"c-exp\"]')"
                "?.textContent || '').includes('png=True')",
                timeout=5000,
            )
            with page.expect_download() as dl_info:
                page.get_by_test_id("btn-dl-png").click()
            dl = dl_info.value
            assert dl.suggested_filename == "studio.png"
            assert FsPath(dl.path()).read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"

            assert console_errors == []
            browser.close()
    finally:
        sys.modules.pop("h1_studio_app", None)
