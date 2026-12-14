"""Phase H3 Performance Regression Benchmarks: Selection, Hit-Testing, History & Animation."""

from __future__ import annotations

import json
import socket
import statistics
import sys
import tempfile
import threading
import time
import tracemalloc
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import uvicorn
from playwright.sync_api import sync_playwright

import pyfront as pf
from pyfront import graphics as gfx
from pyfront import svg as svg_mod
from pyfront.browser_runtime.assets import resolve_pyodide_dir
from pyfront.browser_runtime.client.gfx_core import BBox

OUT_PATH = Path(__file__).resolve().parent / "h3_benchmark_results.json"


def _p95(samples: list[float]) -> float:
    if not samples:
        return 0.0
    s = sorted(samples)
    return round(s[min(len(s) - 1, int(0.95 * (len(s) - 1)))], 4)


def bench_python_interaction(scale: int) -> dict[str, Any]:
    # Build Canvas + SVG scenes of `scale` objects
    c_nodes = [
        gfx.Rect((i * 19) % 740, (i * 13) % 440, 18, 14, fill="#8B5CF6", id=f"bc-{i}")
        for i in range(scale)
    ]
    canvas = gfx.Canvas(*c_nodes, width=800, height=500)
    ced = pf.EditorController(canvas)

    hit_canvas: list[float] = []
    for i in range(25):
        t0 = time.perf_counter()
        ced.adapter.hit_test(float((i * 41) % 760), float((i * 29) % 460))
        hit_canvas.append((time.perf_counter() - t0) * 1000.0)

    marquee_t0 = time.perf_counter()
    selected = ced.selection.select_in_rect(BBox(0, 0, 220, 180))
    marquee_canvas_ms = round((time.perf_counter() - marquee_t0) * 1000.0, 3)

    # Multi-object drag step across selected items
    ced.handle_pointer_down(gfx.CanvasPointerEvent("pointerdown", 10, 10))
    t_drag0 = time.perf_counter()
    if selected:
        for n in selected:
            ced.adapter.translate_by(n, 5.0, 3.0)
    drag_canvas_ms = round((time.perf_counter() - t_drag0) * 1000.0, 3)
    ced.dispose()

    s_nodes = [
        svg_mod.Rect(
            x=(i * 19) % 740,
            y=(i * 13) % 440,
            width=18,
            height=14,
            fill="#22C55E",
            id=f"bs-{i}",
        )
        for i in range(scale)
    ]
    svg_doc = svg_mod.SVG(*s_nodes, width=800, height=500)
    sed = pf.EditorController(svg_doc)
    hit_svg: list[float] = []
    for i in range(15):
        t0 = time.perf_counter()
        sed.adapter.hit_test(float((i * 41) % 760), float((i * 29) % 460))
        hit_svg.append((time.perf_counter() - t0) * 1000.0)

    sm0 = time.perf_counter()
    s_sel = sed.selection.select_in_rect(BBox(0, 0, 220, 180))
    marquee_svg_ms = round((time.perf_counter() - sm0) * 1000.0, 3)
    sed.dispose()

    return {
        "scale": scale,
        "canvas_hit_median_ms": round(statistics.median(hit_canvas), 4),
        "canvas_hit_p95_ms": _p95(hit_canvas),
        "canvas_marquee_ms": marquee_canvas_ms,
        "canvas_selected_count": len(selected),
        "canvas_multi_translate_ms": drag_canvas_ms,
        "svg_hit_median_ms": round(statistics.median(hit_svg), 4),
        "svg_hit_p95_ms": _p95(hit_svg),
        "svg_marquee_ms": marquee_svg_ms,
        "svg_selected_count": len(s_sel),
    }


def bench_history_memory() -> dict[str, Any]:
    """Measure HistoryManager memory across 200 undoable transforms in a 1,000-node scene."""
    nodes = [
        gfx.Rect((i * 17) % 740, (i * 11) % 440, 16, 12, fill="#8B5CF6", id=f"hm-{i}")
        for i in range(1000)
    ]
    canvas = gfx.Canvas(*nodes, width=800, height=500)
    ed = pf.EditorController(canvas)
    target = nodes[0]

    tracemalloc.start()
    snap0 = tracemalloc.take_snapshot()
    for step in range(200):
        before = {target.id: ed.adapter.snapshot_geometry(target)}
        ed.adapter.translate_by(target, 2.0, 1.0)
        after = {target.id: ed.adapter.snapshot_geometry(target)}
        ed.history.record(
            pf.graphics.GeometryCommand(ed.adapter, before, after, label=f"Move-{step}")
        )
    snap1 = tracemalloc.take_snapshot()
    tracemalloc.stop()

    stats = snap1.compare_to(snap0, "lineno")
    added_bytes = sum(max(0, st.size_diff) for st in stats)

    t_undo = time.perf_counter()
    while ed.history.undo():
        pass
    undo_200_ms = round((time.perf_counter() - t_undo) * 1000.0, 3)
    ed.dispose()
    return {
        "history_entries": 200,
        "scene_objects": 1000,
        "history_memory_kb": round(added_bytes / 1024.0, 2),
        "bytes_per_entry": round(added_bytes / 200.0, 1),
        "undo_200_ms": undo_200_ms,
    }


@contextmanager
def _serve_anim_probe():
    import importlib.util

    code = """
import pyfront as pf
from pyfront import graphics as gfx
from pyfront import svg as svg_mod

app = pf.App(title="H3 Anim Probe")

@app.page("/")
def home():
    status = pf.state("idle")
    c_rect = gfx.Rect(20, 40, 80, 60, fill="#8B5CF6", id="anim-c-rect")
    s_rect = svg_mod.Rect(x=20, y=40, width=80, height=60, fill="#22C55E", id="anim-s-rect")
    canvas = gfx.Canvas(c_rect, width=320, height=180, test_id="anim-canvas")
    svg_doc = pf.SVG(s_rect, width=320, height=180, view_box="0 0 320 180", test_id="anim-svg")

    def _run(_e=None):
        status.set("running")
        pf.animate(c_rect, duration=0.3, x=180.0, rotation=45.0).play()
        pf.animate(
            s_rect,
            duration=0.3,
            x=180.0,
            rotation=45.0,
            on_complete=lambda _a: status.set("done"),
        ).play()

    return pf.Column(
        pf.Button("Run Anims", test_id="btn-anim", on_click=_run),
        pf.Text(lambda: status.value, test_id="anim-status"),
        canvas,
        svg_doc,
    )
"""
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "anim_probe.py"
        p.write_text(code, encoding="utf-8")
        spec = importlib.util.spec_from_file_location("h3_anim_probe_mod", p)
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        sys.modules["h3_anim_probe_mod"] = mod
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
            sys.modules.pop("h3_anim_probe_mod", None)


def bench_browser_animation() -> dict[str, Any]:
    if resolve_pyodide_dir() is None:
        return {"skipped": "Pyodide runtime missing"}
    with _serve_anim_probe() as url, sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        page = b.new_page()
        page.goto(url, wait_until="domcontentloaded")
        page.wait_for_function(
            "() => window.__PYFRONT_RUNTIME__?.lifecycle === 'ready'",
            timeout=40000,
        )
        page.wait_for_selector("svg.pf-svg #anim-s-rect", timeout=15000)

        # Capture rAF intervals + workerMsgCount delta during 300ms animations
        before_msgs = page.evaluate("() => window.__PYFRONT_RUNTIME__?.workerMsgCount || 0")
        page.evaluate(
            """() => {
                window.__rafDeltas = [];
                let last = performance.now();
                const tick = (now) => {
                    window.__rafDeltas.push(now - last);
                    last = now;
                    if (window.__rafDeltas.length < 24) requestAnimationFrame(tick);
                };
                requestAnimationFrame(tick);
            }"""
        )
        t0 = time.perf_counter()
        page.get_by_test_id("btn-anim").click()
        page.wait_for_function(
            "() => document.querySelector('[data-testid=\"anim-status\"]')?.textContent === 'done'",
            timeout=10000,
        )
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        after_msgs = page.evaluate("() => window.__PYFRONT_RUNTIME__?.workerMsgCount || 0")
        raf_deltas = page.evaluate("() => window.__rafDeltas || []")
        final_x = page.evaluate(
            "() => Number(document.querySelector('#anim-s-rect')?.getAttribute('x') || 0)"
        )
        b.close()
        return {
            "elapsed_ms": elapsed_ms,
            "final_svg_x": final_x,
            "worker_msgs_during_anim": int(after_msgs - before_msgs),
            "raf_median_frame_ms": round(statistics.median(raf_deltas[1:]), 2)
            if len(raf_deltas) > 2
            else None,
        }


def main() -> None:
    results = {
        "scales": [bench_python_interaction(n) for n in (100, 1000, 10000)],
        "history": bench_history_memory(),
        "browser_animation": bench_browser_animation(),
    }
    OUT_PATH.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
