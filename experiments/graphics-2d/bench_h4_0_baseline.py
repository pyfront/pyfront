"""Phase H4.0 Baseline Benchmarks: Python 3D scene build vs Three.js load vs WebGL render."""

from __future__ import annotations

import json
import socket
import statistics
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx
import uvicorn
from playwright.sync_api import sync_playwright

import pyfront as pf
from pyfront.browser_runtime.assets import resolve_pyodide_dir, resolve_three_dir
from pyfront.graphics3d import (
    AmbientLight,
    BoxGeometry,
    DirectionalLight,
    Mesh,
    PerspectiveCamera,
    Scene,
    StandardMaterial,
    View3D,
)

OUT_PATH = Path(__file__).resolve().parent / "h4_0_baseline.json"


@contextmanager
def _serve(app_obj: pf.App):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        port = int(s.getsockname()[1])
    srv = uvicorn.Server(
        uvicorn.Config(app_obj.asgi_app, host="127.0.0.1", port=port, log_level="warning")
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


def bench_python_scene_serialization(count: int) -> dict[str, Any]:
    t0 = time.perf_counter()
    geom = BoxGeometry(1, 1, 1)
    mat = StandardMaterial(color="#7c5cfc")
    meshes = [
        Mesh(geom, mat, position=((i % 10) * 1.5, 0.0, (i // 10) * 1.5))
        for i in range(count)
    ]
    scene = Scene(AmbientLight(), DirectionalLight(), *meshes)
    t_build = (time.perf_counter() - t0) * 1000.0

    t1 = time.perf_counter()
    spec = scene.to_spec()
    t_spec = (time.perf_counter() - t1) * 1000.0
    payload_bytes = len(json.dumps(spec).encode("utf-8"))
    return {
        "mesh_count": count,
        "python_construct_ms": round(t_build, 3),
        "python_serialize_ms": round(t_spec, 3),
        "spec_json_bytes": payload_bytes,
    }


def bench_browser_webgl_proof() -> dict[str, Any]:
    assert resolve_pyodide_dir() is not None
    assert resolve_three_dir() is not None

    app = pf.App(title="H4.0 Benchmark")

    @app.page("/")
    def home() -> pf.VNode:
        rot = pf.state((0.2, 0.4, 0.0))
        cube = Mesh(
            BoxGeometry(1.5, 1.5, 1.5),
            StandardMaterial(color="#8B5CF6"),
            rotation=rot,
            id="b-cube",
        )
        scene = Scene(AmbientLight(), DirectionalLight(), cube)
        cam = PerspectiveCamera(position=(3.2, 2.4, 4.0))
        return pf.Page(
            pf.Button(
                "Rotate",
                test_id="b-rot",
                on_click=lambda _e: rot.set((rot.peek()[0] + 0.3, 0.5, 0.0)),
            ),
            View3D(scene=scene, camera=cam, width=640, height=400, test_id="b-v3d"),
        )

    with _serve(app) as base_url, sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        page = b.new_page()
        page.goto(base_url, wait_until="domcontentloaded")
        page.wait_for_function(
            "() => { const r = window.__PYFRONT_3D__ || {}; "
            "return Object.values(r).some(s => s.initialized && s.demandRenders >= 1); }",
            timeout=45000,
        )
        rt_timings = page.evaluate("() => window.__PYFRONT_RUNTIME__?.timings || {}")
        v3d_entry = page.evaluate(
            "() => Object.entries(window.__PYFRONT_3D__)[0]"
        )
        vid, stats = v3d_entry[0], v3d_entry[1]

        inc_latencies: list[float] = []
        for _ in range(5):
            prev = page.evaluate("(id) => window.__PYFRONT_3D__[id].demandRenders", vid)
            t0 = time.perf_counter()
            page.get_by_test_id("b-rot").click()
            page.wait_for_function(
                "(args) => window.__PYFRONT_3D__[args.id].demandRenders > args.prev",
                arg={"id": vid, "prev": prev},
                timeout=5000,
            )
            inc_latencies.append((time.perf_counter() - t0) * 1000.0)

        b.close()
        return {
            "pyodide_worker_init_ms": round(float(rt_timings.get("totalWorkerInitMs", 0.0)), 2),
            "three_module_load_ms": round(float(stats.get("loadThreeMs", 0.0)), 2),
            "webgl_init_ms": round(float(stats.get("webglInitMs", 0.0)), 2),
            "first_render_ms": round(float(stats.get("firstRenderMs", 0.0)), 2),
            "webgl_version": stats.get("webglVersion"),
            "draw_calls": stats.get("drawCalls"),
            "triangles": stats.get("triangles"),
            "incremental_update_median_ms": round(statistics.median(inc_latencies), 2),
        }


def main() -> None:
    results = {
        "python_scenes": [bench_python_scene_serialization(n) for n in (1, 100, 1000)],
        "browser_h4_0": bench_browser_webgl_proof(),
    }
    OUT_PATH.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
