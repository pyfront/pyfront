"""Phase H4.2 Benchmarks: Shared vs Separate Materials, Multi-Light, Shadows & Updates."""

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
from pyfront.graphics3d import (
    AmbientLight,
    BoxGeometry,
    DirectionalLight,
    Mesh,
    PerspectiveCamera,
    PointLight,
    Scene,
    ShadowConfig,
    SpotLight,
    StandardMaterial,
    View3D,
)

OUT_PATH = Path(__file__).resolve().parent / "h4_2_material_benchmarks.json"


def _p95(samples: list[float]) -> float:
    if not samples:
        return 0.0
    s = sorted(samples)
    return round(s[min(len(s) - 1, int(0.95 * (len(s) - 1)))], 3)


def _stats(samples: list[float]) -> dict[str, float]:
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


def bench_python_material_scales() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for mode in ("shared", "separate"):
        for n in (1, 100, 1000, 10000):
            t0 = time.perf_counter()
            geom = BoxGeometry(0.5, 0.5, 0.5)
            shared_mat = StandardMaterial(color="#7c5cfc", roughness=0.4)
            meshes: list[Mesh] = []
            for i in range(n):
                mat = (
                    shared_mat
                    if mode == "shared"
                    else StandardMaterial(
                        color=f"#{(i * 37) % 256:02x}64f1",
                        roughness=0.2 + (i % 7) * 0.1,
                    )
                )
                meshes.append(
                    Mesh(
                        geom,
                        mat,
                        position=((i % 100) * 0.65, 0.0, (i // 100) * 0.65),
                    )
                )
            scene = Scene(AmbientLight(), DirectionalLight(), *meshes)
            construct_ms = (time.perf_counter() - t0) * 1000.0

            t1 = time.perf_counter()
            spec = scene.to_spec()
            serialize_ms = (time.perf_counter() - t1) * 1000.0

            view = View3D(scene=scene, camera=PerspectiveCamera())
            scope = pf.Scope()
            emitted: list[dict[str, Any]] = []
            view._bind_reactive_to_scope("bm_mat", scope, emitted.extend)

            mat_samples: list[float] = []
            for k in range(25):
                ts = time.perf_counter()
                meshes[0].material.roughness = 0.15 + (k % 5) * 0.15
                mat_samples.append((time.perf_counter() - ts) * 1000.0)

            rows.append(
                {
                    "mode": mode,
                    "meshes": n,
                    "construct_ms": round(construct_ms, 3),
                    "serialize_ms": round(serialize_ms, 3),
                    "spec_kb": round(len(json.dumps(spec)) / 1024.0, 2),
                    "py_material_update": _stats(mat_samples),
                }
            )
            scope.dispose()
    return rows


def bench_browser_scenarios() -> dict[str, Any]:
    app = pf.App(title="H4.2 Benchmark")

    @app.page("/")
    def index() -> pf.VNode:
        step = pf.state(0)
        geom = BoxGeometry(0.45, 0.45, 0.45)
        shared_mat = StandardMaterial(color="#8b5cf6", roughness=0.45, metalness=0.2, id="b-shared")
        dir_light = DirectionalLight(
            color="#ffffff",
            intensity=1.8,
            position=(4.0, 7.0, 5.0),
            shadow=ShadowConfig(enabled=False, quality="medium"),
            id="b-dir",
        )
        pt_light = PointLight(color="#38bdf8", intensity=8.0, visible=False, id="b-pt")
        sp_light = SpotLight(color="#f472b6", intensity=15.0, visible=False, id="b-sp")
        meshes = [
            Mesh(
                geom,
                shared_mat,
                position=((i % 25) * 0.65 - 7.5, 0.4, (i // 25) * 0.65 - 4.0),
                cast_shadow=(i < 16),
                receive_shadow=(i < 16),
            )
            for i in range(500)
        ]
        scene = Scene(
            AmbientLight(intensity=0.4),
            dir_light,
            pt_light,
            sp_light,
            *meshes,
        )
        view = View3D(scene=scene, camera=PerspectiveCamera(), width=640, height=360, test_id="bv")

        def _update_mat(_e=None) -> None:
            nxt = step.peek() + 1
            shared_mat.roughness = 0.1 + (nxt % 8) * 0.1
            shared_mat.color = "#22c55e" if nxt % 2 == 0 else "#f59e0b"
            step.set(nxt)

        def _enable_multi_lights(_e=None) -> None:
            pt_light.visible = True
            sp_light.visible = True
            step.set(step.peek() + 1)

        def _set_shadow(q: str) -> None:
            if q == "off":
                dir_light.shadow.enabled = False
            elif q == "low":
                dir_light.shadow.quality = "low"
                dir_light.shadow.enabled = True
            elif q == "high":
                dir_light.shadow.quality = "high"
                dir_light.shadow.enabled = True
            else:
                dir_light.shadow.quality = "medium"
                dir_light.shadow.enabled = True
            step.set(step.peek() + 1)

        return pf.Page(
            pf.Column(
                pf.Text(lambda: f"step:{step.value}", test_id="bm-step"),
                pf.Button("Update Mat", on_click=_update_mat, test_id="btn-mat"),
                pf.Button("Multi Light", on_click=_enable_multi_lights, test_id="btn-multi"),
                pf.Button(
                    "Shadow Off", on_click=lambda _e: _set_shadow("off"), test_id="btn-s-off"
                ),
                pf.Button(
                    "Shadow Low", on_click=lambda _e: _set_shadow("low"), test_id="btn-s-low"
                ),
                pf.Button(
                    "Shadow Med", on_click=lambda _e: _set_shadow("med"), test_id="btn-s-med"
                ),
                pf.Button(
                    "Shadow High", on_click=lambda _e: _set_shadow("high"), test_id="btn-s-high"
                ),
                view.to_vnode(),
            )
        )

    results: dict[str, Any] = {}
    with _serve(app) as base_url, sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        page = b.new_page()
        cdp = page.context.new_cdp_session(page)
        cdp.send("Performance.enable")

        def _heap_mb() -> float:
            metrics = cdp.send("Performance.getMetrics")["metrics"]
            for m in metrics:
                if m["name"] == "JSHeapUsedSize":
                    return round(m["value"] / (1024.0 * 1024.0), 2)
            return 0.0

        page.goto(base_url, wait_until="domcontentloaded")
        page.wait_for_function(
            "() => Object.values(window.__PYFRONT_3D__ || {}).some("
            "s => s.initialized && s.demandRenders >= 1)",
            timeout=45000,
        )
        vid = page.evaluate("() => Object.keys(window.__PYFRONT_3D__)[0]")
        init_stats = page.evaluate("(v) => window.__PYFRONT_3D__[v]", vid)
        results["boot_500_meshes"] = {
            "load_three_ms": round(init_stats["loadThreeMs"], 2),
            "webgl_init_ms": round(init_stats["webglInitMs"], 2),
            "first_render_ms": round(init_stats["firstRenderMs"], 2),
            "materials": init_stats["materials"],
            "geometries": init_stats["geometries"],
            "heap_mb_start": _heap_mb(),
        }

        wall_samples: list[float] = []
        lookup_samples: list[float] = []
        render_samples: list[float] = []
        for idx in range(1, 21):
            t0 = time.perf_counter()
            page.get_by_test_id("btn-mat").click()
            page.wait_for_function(
                f"() => document.querySelector('[data-testid=\"bm-step\"]')?.textContent === "
                f"'step:{idx}'",
                timeout=5000,
            )
            wall_samples.append((time.perf_counter() - t0) * 1000.0)
            st = page.evaluate("(v) => window.__PYFRONT_3D__[v].lastPatchStats", vid)
            lookup_samples.append(float(st["lookupMutateMs"]))
            render_samples.append(float(st["renderExecMs"]))

        results["incremental_shared_mat_updates_20"] = {
            "wall": _stats(wall_samples),
            "js_lookup_mutate": _stats(lookup_samples),
            "webgl_render": _stats(render_samples),
        }

        # Shadow presets & multi-light render cost
        shadow_timings: dict[str, float] = {}
        cur_step = 20
        for label, btn_id in (
            ("multi_light", "btn-multi"),
            ("shadow_low_512", "btn-s-low"),
            ("shadow_med_1024", "btn-s-med"),
            ("shadow_high_2048", "btn-s-high"),
            ("shadow_off", "btn-s-off"),
        ):
            cur_step += 1
            page.get_by_test_id(btn_id).click()
            page.wait_for_function(
                f"() => document.querySelector('[data-testid=\"bm-step\"]')?.textContent === "
                f"'step:{cur_step}'",
                timeout=5000,
            )
            st = page.evaluate("(v) => window.__PYFRONT_3D__[v].lastPatchStats", vid)
            shadow_timings[label] = float(st["renderExecMs"])

        end_stats = page.evaluate("(v) => window.__PYFRONT_3D__[v]", vid)
        results["shadow_and_multilight_render_ms"] = shadow_timings
        results["heap_mb_end"] = _heap_mb()
        results["end_gpu_resources"] = {
            "materials": end_stats["materials"],
            "geometries": end_stats["geometries"],
            "textures": end_stats["textures"],
        }
        b.close()
    return results


def main() -> None:
    payload = {
        "python_material_scales": bench_python_material_scales(),
        "browser_scenarios": bench_browser_scenarios(),
    }
    OUT_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(json.dumps(payload, indent=2))


if __name__ == "__main__":
    main()
