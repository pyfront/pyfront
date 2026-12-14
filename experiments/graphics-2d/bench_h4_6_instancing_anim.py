"""Phase H4.6 Benchmarks: InstancedMesh Single-Draw-Call Scaling & 60fps Animation Overhead."""

from __future__ import annotations

import json
import socket
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx
import uvicorn
from playwright.sync_api import sync_playwright

import pyfront as pf
from pyfront.graphics3d import (
    AmbientLight,
    Animation3D,
    AnimationClip3D,
    BoxGeometry,
    DirectionalLight,
    InstancedMesh,
    KeyframeTrack3D,
    Mesh,
    PerspectiveCamera,
    Scene,
    StandardMaterial,
    View3D,
)

OUT_PATH = Path(__file__).resolve().parent / "h4_6_benchmarks.json"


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


def bench_python_instancing() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for n in (1, 100, 1000, 10000, 50000):
        t0 = time.perf_counter()
        inst = InstancedMesh(BoxGeometry(0.2, 0.2, 0.2), StandardMaterial(), count=n)
        for i in range(n):
            inst.set_transform_at(i, position=((i % 200) * 0.3, 0.0, (i // 200) * 0.3))
        construct_ms = (time.perf_counter() - t0) * 1000.0
        t1 = time.perf_counter()
        _header, payload = inst._pack_binary()
        pack_ms = (time.perf_counter() - t1) * 1000.0
        rows.append(
            {
                "instances": n,
                "construct_ms": round(construct_ms, 3),
                "binary_pack_ms": round(pack_ms, 3),
                "binary_kb": round(len(payload) / 1024.0, 2),
            }
        )
    return rows


def _build_bench_app(instance_count: int) -> pf.App:
    if instance_count == 1000:
        app = pf.App(title="H4.6 Instancing 1000")

        @app.page("/")
        def index_1k() -> pf.VNode:
            geom = BoxGeometry(0.2, 0.2, 0.2)
            mat = StandardMaterial(color="#ffffff", roughness=0.5)
            inst = InstancedMesh(geom, mat, count=1000, id="bm-inst")
            for i in range(1000):
                inst.set_transform_at(
                    i, position=((i % 100) * 0.3 - 15.0, 0.0, (i // 100) * 0.3 - 15.0)
                )
                inst.set_color_at(i, "#8b5cf6" if i % 2 == 0 else "#38bdf8")

            spin_cube = Mesh(
                BoxGeometry(0.9, 0.9, 0.9),
                StandardMaterial(color="#22c55e"),
                position=(0.0, 1.5, 0.0),
                id="bm-anim-cube",
            )
            anim = Animation3D(
                AnimationClip3D(
                    "Spin",
                    [
                        KeyframeTrack3D(
                            spin_cube, "rotation", [(0.0, (0, 0, 0)), (1.0, (0, 6.283, 0))]
                        )
                    ],
                ),
                loop="repeat",
                auto_play=True,
                id="bm-anim",
            )
            cam = PerspectiveCamera(fov=50, position=(0.0, 12.0, 22.0), target=(0.0, 0.0, 0.0))
            return pf.Page(
                View3D(
                    scene=Scene(AmbientLight(), DirectionalLight(), inst, spin_cube),
                    camera=cam,
                    animations=[anim],
                    width=640,
                    height=360,
                    test_id="bv",
                ).to_vnode()
            )

        return app

    app = pf.App(title="H4.6 Instancing 10000")

    @app.page("/")
    def index_10k() -> pf.VNode:
        geom = BoxGeometry(0.2, 0.2, 0.2)
        mat = StandardMaterial(color="#ffffff", roughness=0.5)
        inst = InstancedMesh(geom, mat, count=10000, id="bm-inst")
        for i in range(10000):
            inst.set_transform_at(
                i, position=((i % 100) * 0.3 - 15.0, 0.0, (i // 100) * 0.3 - 15.0)
            )
            inst.set_color_at(i, "#8b5cf6" if i % 2 == 0 else "#38bdf8")

        spin_cube = Mesh(
            BoxGeometry(0.9, 0.9, 0.9),
            StandardMaterial(color="#22c55e"),
            position=(0.0, 1.5, 0.0),
            id="bm-anim-cube",
        )
        anim = Animation3D(
            AnimationClip3D(
                "Spin",
                [
                    KeyframeTrack3D(
                        spin_cube, "rotation", [(0.0, (0, 0, 0)), (1.0, (0, 6.283, 0))]
                    )
                ],
            ),
            loop="repeat",
            auto_play=True,
            id="bm-anim",
        )
        cam = PerspectiveCamera(fov=50, position=(0.0, 12.0, 22.0), target=(0.0, 0.0, 0.0))
        return pf.Page(
            View3D(
                scene=Scene(AmbientLight(), DirectionalLight(), inst, spin_cube),
                camera=cam,
                animations=[anim],
                width=640,
                height=360,
                test_id="bv",
            ).to_vnode()
        )

    return app


def bench_browser_instancing_and_animation() -> dict[str, Any]:
    out: dict[str, Any] = {}
    for n in (1000, 10000):
        app = _build_bench_app(n)

        with _serve(app) as base_url, sync_playwright() as p:
            b = p.chromium.launch(headless=True)
            page = b.new_page()
            ws_frames: list[str] = []
            ready_state = {"ok": False}

            def _track_req(
                req: Any,
                buf: list[str] = ws_frames,
                flag: dict[str, bool] = ready_state,
            ) -> None:
                if flag["ok"]:
                    buf.append(req.url)

            page.on("request", _track_req)
            page.goto(base_url, wait_until="domcontentloaded")
            page.wait_for_function(
                "() => Object.values(window.__PYFRONT_3D__ || {}).some("
                "s => s.initialized && s.demandRenders >= 1)",
                timeout=45000,
            )
            ready_state["ok"] = True
            renders0 = page.evaluate(
                "() => Object.values(window.__PYFRONT_3D__)[0].demandRenders"
            )
            time.sleep(0.5)
            renders1 = page.evaluate(
                "() => Object.values(window.__PYFRONT_3D__)[0].demandRenders"
            )
            vid = page.evaluate("() => Object.keys(window.__PYFRONT_3D__)[0]")
            st = page.evaluate("(v) => window.__PYFRONT_3D__[v]", vid)
            ist = page.evaluate(
                "(v) => window.__PYFRONT_3D_INSPECT__[v].getInstancedMeshState('bm-inst')", vid
            )
            out[f"instances_{n}"] = {
                "draw_calls": st["drawCalls"],
                "geometries": st["geometries"],
                "inst_count": ist["count"],
                "has_color": ist["hasColor"],
                "renders_in_500ms": renders1 - renders0,
                "post_ready_network_reqs": len(ws_frames),
            }
            b.close()
    return out


def main() -> None:
    payload = {
        "python_instancing_scales": bench_python_instancing(),
        "browser_instancing_and_animation": bench_browser_instancing_and_animation(),
    }
    OUT_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(json.dumps(payload, indent=2))


if __name__ == "__main__":
    main()
