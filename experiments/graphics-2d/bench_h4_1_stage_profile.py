"""Phase H4.1 Stage-by-Stage Investigation of the H4.0 98ms Incremental Update."""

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

OUT_PATH = Path(__file__).resolve().parent / "h4_1_stage_profile.json"


def _p95(samples: list[float]) -> float:
    if not samples:
        return 0.0
    s = sorted(samples)
    return round(s[min(len(s) - 1, int(0.95 * (len(s) - 1)))], 3)


def _summary(samples: list[float]) -> dict[str, float]:
    return {
        "median_ms": round(statistics.median(samples), 3) if samples else 0.0,
        "p95_ms": _p95(samples),
    }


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


def measure_python_stages(iterations: int = 30) -> dict[str, Any]:
    rot = pf.state((0.1, 0.2, 0.0))
    cube = Mesh(
        BoxGeometry(1.5, 1.5, 1.5),
        StandardMaterial(color="#8B5CF6"),
        rotation=rot,
        id="prof-cube",
    )
    scene = Scene(AmbientLight(), DirectionalLight(), cube)
    cam = PerspectiveCamera(position=(3.2, 2.4, 4.0))
    view = View3D(scene=scene, camera=cam)

    captured: list[list[dict[str, Any]]] = []
    scope = pf.Scope()
    view._bind_reactive_to_scope("pf-0.d.0.0", scope, captured.append)

    prop_reactive_ms: list[float] = []
    json_ser_ms: list[float] = []
    for i in range(iterations):
        captured.clear()
        t0 = time.perf_counter()
        rot.set((0.1 + i * 0.05, 0.2, 0.0))
        t1 = time.perf_counter()
        _ = json.dumps(captured)
        t2 = time.perf_counter()
        prop_reactive_ms.append((t1 - t0) * 1000.0)
        json_ser_ms.append((t2 - t1) * 1000.0)

    scope.dispose()
    return {
        "python_prop_and_reactive": _summary(prop_reactive_ms),
        "python_json_serialize": _summary(json_ser_ms),
    }


def measure_browser_stages(iterations: int = 12) -> dict[str, Any]:
    assert resolve_pyodide_dir() is not None
    assert resolve_three_dir() is not None

    app = pf.App(title="H4.1 Stage Profiler")

    @app.page("/")
    def home() -> pf.VNode:
        rot = pf.state((0.2, 0.4, 0.0))
        cube = Mesh(
            BoxGeometry(1.5, 1.5, 1.5),
            StandardMaterial(color="#8B5CF6"),
            rotation=rot,
            id="prof-cube",
        )
        scene = Scene(AmbientLight(), DirectionalLight(), cube)
        cam = PerspectiveCamera(position=(3.2, 2.4, 4.0))
        return pf.Page(
            pf.Button(
                "Rotate",
                test_id="prof-rot",
                on_click=lambda _e: rot.set((rot.peek()[0] + 0.15, 0.4, 0.0)),
            ),
            View3D(scene=scene, camera=cam, width=640, height=400, test_id="prof-v3d"),
        )

    pw_e2e_ms: list[float] = []
    inpage_click_to_render_ms: list[float] = []
    worker_roundtrip_ms: list[float] = []
    main_queue_plus_render_ms: list[float] = []

    with _serve(app) as base_url, sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        page = b.new_page()
        page.add_init_script(
            """
            (() => {
              const OrigWorker = window.Worker;
              window.__PF_STAGE__ = { sentDomAt: 0, recvPatchAt: 0 };
              window.Worker = function(...args) {
                const w = new OrigWorker(...args);
                const origPost = w.postMessage.bind(w);
                w.postMessage = (msg, xfer) => {
                  if (msg && msg.type === "dom_event") {
                    window.__PF_STAGE__.sentDomAt = performance.now();
                  }
                  return origPost(msg, xfer);
                };
                w.addEventListener("message", (ev) => {
                  if (ev.data && ev.data.type === "patches") {
                    window.__PF_STAGE__.recvPatchAt = performance.now();
                  }
                });
                return w;
              };
            })();
            """
        )
        page.goto(base_url, wait_until="domcontentloaded")
        page.wait_for_function(
            "() => Object.values(window.__PYFRONT_3D__ || {}).some("
            "s => s.initialized && s.demandRenders >= 1)",
            timeout=45000,
        )

        # Warm up 1 click
        prev = page.evaluate("() => Object.values(window.__PYFRONT_3D__)[0].demandRenders")
        page.get_by_test_id("prof-rot").click()
        page.wait_for_function(
            "(p) => Object.values(window.__PYFRONT_3D__)[0].demandRenders > p",
            arg=prev,
            timeout=5000,
        )

        for _ in range(iterations):
            prev = page.evaluate("() => Object.values(window.__PYFRONT_3D__)[0].demandRenders")
            t0 = time.perf_counter()
            page.get_by_test_id("prof-rot").click()
            page.wait_for_function(
                "(p) => Object.values(window.__PYFRONT_3D__)[0].demandRenders > p",
                arg=prev,
                timeout=5000,
            )
            pw_e2e_ms.append((time.perf_counter() - t0) * 1000.0)

        for _ in range(iterations):
            res = page.evaluate(
                """() => new Promise(resolve => {
                    const entry = Object.entries(window.__PYFRONT_3D__)[0];
                    const vid = entry[0];
                    const prev = entry[1].demandRenders;
                    const tClick = performance.now();
                    document.querySelector('[data-testid="prof-rot"]').click();
                    const poll = () => {
                        const s = window.__PYFRONT_3D__[vid];
                        if (s.demandRenders > prev) {
                            const tDone = performance.now();
                            const st = window.__PF_STAGE__;
                            resolve({
                                totalInPageMs: tDone - tClick,
                                workerRoundTripMs: st.recvPatchAt - st.sentDomAt,
                                mainRafAndRenderMs: tDone - st.recvPatchAt,
                            });
                        } else {
                            requestAnimationFrame(poll);
                        }
                    };
                    requestAnimationFrame(poll);
                })"""
            )
            inpage_click_to_render_ms.append(float(res["totalInPageMs"]))
            worker_roundtrip_ms.append(float(res["workerRoundTripMs"]))
            main_queue_plus_render_ms.append(float(res["mainRafAndRenderMs"]))

        b.close()

    return {
        "playwright_click_to_wait_ms": _summary(pw_e2e_ms),
        "inpage_click_to_rendered_ms": _summary(inpage_click_to_render_ms),
        "worker_python_roundtrip_ms": _summary(worker_roundtrip_ms),
        "main_enqueue_to_rendered_ms": _summary(main_queue_plus_render_ms),
        "playwright_ipc_overhead_ms": round(
            statistics.median(pw_e2e_ms) - statistics.median(inpage_click_to_render_ms), 3
        ),
    }


def main() -> None:
    out = {
        "python_host_stages": measure_python_stages(),
        "browser_stages_baseline": measure_browser_stages(),
    }
    OUT_PATH.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
