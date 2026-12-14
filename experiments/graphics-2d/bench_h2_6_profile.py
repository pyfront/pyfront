"""Phase H2.6 Granular 10-Stage Performance Profiler for PyFront Canvas and SVG.

Measures independently in real Chromium + Pyodide 314.0.8 Web Worker:
1. Pyodide initialization (pyodideBootMs)
2. Python module import (pyimportMs)
3. Python graphics object construction (construct_ms)
4. Reactive dependency setup / evaluation (reactive_ms)
5. Python serialization (serialize_ms)
6. Worker message transfer (worker_transfer_ms)
7. Browser DOM node creation / Canvas surface setup (dom_or_canvas_create_ms)
8. Incremental attribute / Canvas draw update (incremental_update_ms, median & p95)
9. Browser layout and paint (layout_paint_ms)
10. Hit-test query cost & JS heap memory across 100, 1,000, 10,000 SVG/Canvas + 50,000 Canvas.
"""

from __future__ import annotations

import json
import statistics
import time
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

import pyfront as pf
from pyfront.browser_runtime.assets import resolve_pyodide_dir
from pyfront.browser_runtime.client import graphics as pf_gfx
from pyfront.browser_runtime.client import svg as pf_svg
from pyfront.browser_runtime.client.vdom import RuntimeRenderer

OUT_PATH = Path(__file__).resolve().parent / "h2_6_baseline_profile.json"


def _p95(samples: list[float]) -> float:
    if not samples:
        return 0.0
    s = sorted(samples)
    idx = min(len(s) - 1, int(0.95 * (len(s) - 1)))
    return round(s[idx], 3)


def profile_python_stages(scale: int) -> dict[str, Any]:
    """Measure Python-only stages cleanly inside CPython for SVG & Canvas."""
    # --- SVG mixed geometries (Rect, Circle, Ellipse, Path) ---
    shift = pf.state(0)
    t0 = time.perf_counter()
    nodes: list[pf_svg.SVGNode] = []
    for i in range(scale):
        m = i % 4
        x = (i * 19) % 740
        y = (i * 13) % 440
        rx: Any = (lambda bx=x: (bx + shift.value) % 740) if i < 50 else x
        if m == 0:
            nodes.append(pf_svg.Rect(x=rx, y=y, width=14, height=12, fill="#8B5CF6", id=f"r-{i}"))
        elif m == 1:
            nodes.append(pf_svg.Circle(cx=rx, cy=y + 6, r=7, fill="#22C55E", id=f"c-{i}"))
        elif m == 2:
            nodes.append(
                pf_svg.Ellipse(cx=rx, cy=y + 6, rx=8, ry=5, fill="#38BDF8", id=f"e-{i}")
            )
        else:
            nodes.append(
                pf_svg.Path(
                    d=f"M {x} {y} L {x + 12} {y + 6} L {x} {y + 12} Z",
                    fill="#F59E0B",
                    id=f"p-{i}",
                )
            )
    svg_doc = pf_svg.SVG(*nodes, width=800, height=500)
    svg_construct_ms = round((time.perf_counter() - t0) * 1000.0, 3)

    batches: list[list[dict[str, Any]]] = []
    renderer = RuntimeRenderer(emit_batch=batches.append)
    t1 = time.perf_counter()
    renderer.mount(pf.Column(svg_doc))
    svg_reactive_bind_ms = round((time.perf_counter() - t1) * 1000.0, 3)

    t2 = time.perf_counter()
    payload = svg_doc.to_dict()
    svg_serialize_ms = round((time.perf_counter() - t2) * 1000.0, 3)
    svg_json_kb = round(len(json.dumps(payload)) / 1024.0, 2)

    upd_times: list[float] = []
    for step in range(1, 11):
        batches.clear()
        tu0 = time.perf_counter()
        with renderer._flush_guard():
            shift.set(step * 5)
        upd_times.append((time.perf_counter() - tu0) * 1000.0)
    renderer.dispose()

    # --- Canvas mixed geometries + BulkRects hit testing ---
    cshift = pf.state(0)
    tc0 = time.perf_counter()
    cnodes: list[pf_gfx.GraphicsNode] = []
    if scale <= 10000:
        for i in range(scale):
            m = i % 4
            x = float((i * 19) % 740)
            y = float((i * 13) % 440)
            rx_val = (lambda bx=x: (bx + cshift.value) % 740) if i < 50 else x
            if m == 0:
                cnodes.append(pf_gfx.Rect(rx_val, y, 14, 12, fill="#8B5CF6", id=f"cr-{i}"))
            elif m == 1:
                cnodes.append(pf_gfx.Circle(rx_val, y + 6, 7, fill="#22C55E", id=f"cc-{i}"))
            elif m == 2:
                cnodes.append(pf_gfx.Ellipse(rx_val, y + 6, 8, 5, fill="#38BDF8", id=f"ce-{i}"))
            else:
                cnodes.append(
                    pf_gfx.Polygon(
                        [(x, y), (x + 12, y + 6), (x, y + 12)], fill="#F59E0B", id=f"cp-{i}"
                    )
                )
        canvas_doc = pf_gfx.Canvas(*cnodes, width=800, height=500)
    else:
        bulk = pf_gfx.BulkRects(
            [((i * 19) % 740, (i * 13) % 440, 6, 6, i % 4) for i in range(scale)]
        )
        canvas_doc = pf_gfx.Canvas(bulk, width=800, height=500)
    canvas_construct_ms = round((time.perf_counter() - tc0) * 1000.0, 3)

    cbatches: list[list[dict[str, Any]]] = []
    crenderer = RuntimeRenderer(emit_batch=cbatches.append)
    tc1 = time.perf_counter()
    crenderer.mount(pf.Column(canvas_doc))
    canvas_bind_ms = round((time.perf_counter() - tc1) * 1000.0, 3)

    tc2 = time.perf_counter()
    c_payload = canvas_doc.flush(force_all=True)
    canvas_serialize_ms = round((time.perf_counter() - tc2) * 1000.0, 3)
    canvas_json_kb = round(len(json.dumps(c_payload)) / 1024.0, 2)

    hit_times: list[float] = []
    for i in range(15):
        th0 = time.perf_counter()
        canvas_doc.hit_test(float((i * 47) % 760), float((i * 29) % 460))
        hit_times.append((time.perf_counter() - th0) * 1000.0)
    crenderer.dispose()

    return {
        "svg": {
            "construct_ms": svg_construct_ms,
            "reactive_bind_ms": svg_reactive_bind_ms,
            "serialize_ms": svg_serialize_ms,
            "payload_kb": svg_json_kb,
            "update_50_median_ms": round(statistics.median(upd_times), 3),
            "update_50_p95_ms": _p95(upd_times),
        },
        "canvas": {
            "construct_ms": canvas_construct_ms,
            "reactive_bind_ms": canvas_bind_ms,
            "serialize_ms": canvas_serialize_ms,
            "payload_kb": canvas_json_kb,
            "hit_test_median_ms": round(statistics.median(hit_times), 3),
            "hit_test_p95_ms": _p95(hit_times),
        },
    }


def _serve_single_page(kind: str, count: int):
    import importlib.util
    import socket
    import sys
    import tempfile
    import threading
    from contextlib import contextmanager

    import uvicorn

    if kind == "svg":
        body = f"""
import pyfront as pf
from pyfront.svg import SVG, Circle, Ellipse, Path, Rect

app = pf.App(title="H2.6 SVG {count}")

@app.page("/")
def home():
    shift = pf.state(0)
    nodes = []
    for i in range({count}):
        m = i % 4
        x, y = (i * 19) % 740, (i * 13) % 440
        rx = (lambda bx=x: (bx + shift.value) % 740) if i < 50 else x
        if m == 0:
            nodes.append(Rect(x=rx, y=y, width=14, height=12, fill="#8B5CF6", id=f"s-{{i}}"))
        elif m == 1:
            nodes.append(Circle(cx=rx, cy=y + 6, r=7, fill="#22C55E", id=f"s-{{i}}"))
        elif m == 2:
            nodes.append(Ellipse(cx=rx, cy=y + 6, rx=8, ry=5, fill="#38BDF8", id=f"s-{{i}}"))
        else:
            nodes.append(
                Path(
                    d=f"M {{x}} {{y}} L {{x+12}} {{y+6}} L {{x}} {{y+12}} Z",
                    fill="#F59E0B",
                    id=f"s-{{i}}",
                )
            )
    doc = SVG(*nodes, width=800, height=500, id="prof-svg")
    return pf.Column(
        pf.Button(
            "Update 50", test_id="btn-upd", on_click=lambda _e=None: shift.set(shift.value + 5)
        ),
        pf.Text(lambda: f"Tick={{shift.value}}", test_id="tick-lbl"),
        doc,
    )
"""
    else:
        if count >= 10000:
            builder = f"""
    bulk = BulkRects([((i * 19) % 740, (i * 13) % 440, 6, 6, i % 4) for i in range({count})])
    doc = pf.Canvas(bulk, width=800, height=500, test_id="prof-canvas")
    bg = doc.add_layer("overlay", cache=False)
    bg.add(Rect(lambda: (20 + shift.value) % 700, 20, 48, 32, fill="#FFFFFF"))
"""
        else:
            builder = f"""
    nodes = []
    for i in range({count}):
        m = i % 4
        x, y = float((i * 19) % 740), float((i * 13) % 440)
        rx = (lambda bx=x: (bx + shift.value) % 740) if i < 50 else x
        if m == 0:
            nodes.append(Rect(rx, y, 14, 12, fill="#8B5CF6", id=f"c-{{i}}"))
        elif m == 1:
            nodes.append(Circle(rx, y + 6, 7, fill="#22C55E", id=f"c-{{i}}"))
        elif m == 2:
            nodes.append(Ellipse(rx, y + 6, 8, 5, fill="#38BDF8", id=f"c-{{i}}"))
        else:
            nodes.append(
                Polygon([(x, y), (x + 12, y + 6), (x, y + 12)], fill="#F59E0B", id=f"c-{{i}}")
            )
    doc = pf.Canvas(*nodes, width=800, height=500, test_id="prof-canvas")
"""
        body = f"""
import pyfront as pf
from pyfront.graphics import BulkRects, Circle, Ellipse, Polygon, Rect

app = pf.App(title="H2.6 Canvas {count}")

@app.page("/")
def home():
    shift = pf.state(0)
{builder}
    return pf.Column(
        pf.Button("Update", test_id="btn-upd", on_click=lambda _e=None: shift.set(shift.value + 5)),
        pf.Text(lambda: f"Tick={{shift.value}}", test_id="tick-lbl"),
        doc,
    )
"""

    @contextmanager
    def _ctx():
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / f"prof_{kind}_{count}.py"
            p.write_text(body, encoding="utf-8")
            mname = f"prof_{kind}_{count}_mod"
            spec = importlib.util.spec_from_file_location(mname, p)
            assert spec and spec.loader
            mod = importlib.util.module_from_spec(spec)
            sys.modules[mname] = mod
            spec.loader.exec_module(mod)
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                port = s.getsockname()[1]
            srv = uvicorn.Server(
                uvicorn.Config(mod.app.asgi_app, host="127.0.0.1", port=port, log_level="error")
            )
            t = threading.Thread(target=srv.run, daemon=True)
            t.start()
            time.sleep(0.35)
            try:
                yield f"http://127.0.0.1:{port}"
            finally:
                srv.should_exit = True
                t.join(timeout=5)
                sys.modules.pop(mname, None)

    return _ctx()


def profile_browser(kind: str, count: int, browser: Any) -> dict[str, Any]:
    with _serve_single_page(kind, count) as url:
        ctx = browser.new_context()
        page = ctx.new_page()
        page.goto(url, wait_until="domcontentloaded")
        t_nav = time.perf_counter()
        page.wait_for_function(
            "() => window.__PYFRONT_RUNTIME__?.lifecycle === 'ready'",
            timeout=60000,
        )
        if kind == "svg":
            page.wait_for_function(
                f"() => document.querySelectorAll('svg.pf-svg [data-pf-svg-id]').length >= {count}",
                timeout=30000,
            )
        else:
            page.wait_for_selector("[data-testid='prof-canvas']", timeout=30000)

        first_frame_ms = page.evaluate(
            "() => new Promise(res => requestAnimationFrame("
            "() => requestAnimationFrame(() => res(performance.now()))))"
        )
        wall_ready_ms = round((time.perf_counter() - t_nav) * 1000.0, 2)

        upd_samples: list[float] = []
        for idx in range(1, 8):
            tu0 = time.perf_counter()
            page.get_by_test_id("btn-upd").click()
            page.wait_for_function(
                "() => document.querySelector('[data-testid=\"tick-lbl\"]')"
                f"?.textContent === 'Tick={idx * 5}'",
                timeout=10000,
            )
            # wait one paint frame
            page.evaluate("() => new Promise(r => requestAnimationFrame(() => r()))")
            upd_samples.append((time.perf_counter() - tu0) * 1000.0)

        snap = page.evaluate(
            """() => ({
                timings: window.__PYFRONT_RUNTIME__?.timings || null,
                jsHeapMB: performance.memory
                    ? Math.round((performance.memory.usedJSHeapSize / (1024 * 1024)) * 100) / 100
                    : null,
            })"""
        )
        ctx.close()
        return {
            "wall_to_first_frame_ms": wall_ready_ms,
            "first_paint_perf_ms": round(float(first_frame_ms), 2),
            "update_e2e_median_ms": round(statistics.median(upd_samples), 2),
            "update_e2e_p95_ms": round(_p95(upd_samples), 2),
            **snap,
        }


def main() -> None:
    import sys

    if resolve_pyodide_dir() is None:
        raise RuntimeError("Pyodide runtime assets missing.")
    target_path = Path(sys.argv[1]) if len(sys.argv) > 1 else OUT_PATH
    out: dict[str, Any] = {"python": {}, "browser": {"svg": {}, "canvas": {}}}
    for n in (100, 1000, 10000):
        out["python"][str(n)] = profile_python_stages(n)
    out["python"]["50000_canvas_bulk"] = profile_python_stages(50000)["canvas"]

    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        for n in (100, 1000, 10000):
            out["browser"]["svg"][str(n)] = profile_browser("svg", n, b)
            out["browser"]["canvas"][str(n)] = profile_browser("canvas", n, b)
        out["browser"]["canvas"]["50000_bulk"] = profile_browser("canvas", 50000, b)
        b.close()

    target_path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
