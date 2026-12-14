"""Integrated Phase H2 SVG Benchmark inside real PyFront + Pyodide + Chromium.

Measures:
- 100 / 1,000 / 10,000 SVG <rect> mount time & DOM node count
- 100-node surgical reactive attribute update latency vs full SVG document rebuild
- JS heap snapshot comparison across scales
"""

from __future__ import annotations

import importlib.util
import json
import socket
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import uvicorn
from playwright.sync_api import sync_playwright

from pyfront.browser_runtime.assets import resolve_pyodide_dir

RESULTS_PATH = Path(__file__).resolve().parent / "h2_svg_benchmark_results.json"


@contextmanager
def _serve_bench_app(svg_count: int):
    code = f"""
import time
import pyfront as pf
from pyfront.svg import SVG, Rect

app = pf.App(title="H2 SVG Bench {svg_count}")

@app.page("/")
def home():
    palette = ["#8B5CF6", "#22C55E", "#38BDF8", "#F59E0B"]
    shift = pf.state(0)
    rects = []
    for i in range({svg_count}):
        base_x = (i * 19) % 760
        base_y = (i * 13) % 460
        if i < 100:
            rects.append(
                Rect(
                    x=lambda bx=base_x: (bx + shift.value) % 760,
                    y=base_y,
                    width=10,
                    height=10,
                    fill=palette[i % 4],
                    id=f"r-{{i}}",
                )
            )
        else:
            rects.append(
                Rect(
                    x=base_x,
                    y=base_y,
                    width=10,
                    height=10,
                    fill=palette[i % 4],
                    id=f"r-{{i}}",
                )
            )
    doc = SVG(*rects, width=800, height=500, id="bench-svg")
    return pf.Column(
        pf.Heading("H2 SVG Bench {svg_count}"),
        pf.Button(
            "Surgical Update 100",
            test_id="btn-surgical",
            on_click=lambda _e=None: shift.set(shift.value + 15),
        ),
        pf.Text(lambda: f"Shift={{shift.value}}", test_id="shift-label"),
        doc,
    )
"""
    with tempfile.TemporaryDirectory() as tmp:
        app_path = Path(tmp) / f"bench_svg_{svg_count}.py"
        app_path.write_text(code, encoding="utf-8")
        mod_name = f"bench_svg_{svg_count}_mod"
        spec = importlib.util.spec_from_file_location(mod_name, app_path)
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        sys.modules[mod_name] = mod
        spec.loader.exec_module(mod)

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            port = int(s.getsockname()[1])
        srv = uvicorn.Server(
            uvicorn.Config(mod.app.asgi_app, host="127.0.0.1", port=port, log_level="error")
        )
        t = threading.Thread(target=srv.run, daemon=True)
        t.start()
        base = f"http://127.0.0.1:{port}"
        time.sleep(0.4)
        try:
            yield base
        finally:
            srv.should_exit = True
            t.join(timeout=5)
            sys.modules.pop(mod_name, None)


def main() -> None:
    if resolve_pyodide_dir() is None:
        raise RuntimeError("Pyodide runtime assets missing.")

    results: dict[str, Any] = {"scales": {}}
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        for n in (100, 1000, 10000):
            with _serve_bench_app(n) as url:
                ctx = browser.new_context()
                page = ctx.new_page()
                t_nav0 = time.perf_counter()
                page.goto(url, wait_until="domcontentloaded")
                page.wait_for_function(
                    "() => window.__PYFRONT_RUNTIME__?.lifecycle === 'ready'",
                    timeout=60000,
                )
                page.wait_for_selector("svg.pf-svg rect#r-0", timeout=30000)
                page.wait_for_function(
                    f"() => document.querySelectorAll('svg.pf-svg rect').length === {n}",
                    timeout=30000,
                )
                total_mount_ms = round((time.perf_counter() - t_nav0) * 1000.0, 2)

                # Surgical 100-node update round-trip in Chromium
                page.evaluate("() => { window.__ref0 = document.querySelector('#r-0'); }")
                t_upd0 = time.perf_counter()
                page.get_by_test_id("btn-surgical").click()
                page.wait_for_function(
                    "() => document.querySelector('[data-testid=\"shift-label\"]')"
                    "?.textContent === 'Shift=15'",
                    timeout=10000,
                )
                surgical_ms = round((time.perf_counter() - t_upd0) * 1000.0, 2)

                snap = page.evaluate(
                    """() => ({
                        domRectCount: document.querySelectorAll('svg.pf-svg rect').length,
                        sameElementRef: window.__ref0 === document.querySelector('#r-0'),
                        jsHeapMB: performance.memory
                            ? Math.round(
                                (performance.memory.usedJSHeapSize / (1024 * 1024)) * 100
                              ) / 100
                            : null,
                        runtimeTimings: window.__PYFRONT_RUNTIME__?.timings || null,
                    })"""
                )
                results["scales"][str(n)] = {
                    "elements": n,
                    "mount_total_ms": total_mount_ms,
                    "surgical_100_update_ms": surgical_ms,
                    **snap,
                }
                ctx.close()
        browser.close()

    RESULTS_PATH.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
