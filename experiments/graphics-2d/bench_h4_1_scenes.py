"""Phase H4.1 Scene Graph & Transformation Performance Benchmarks (1 to 10,000 meshes)."""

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
    Group,
    Mesh,
    PerspectiveCamera,
    Scene,
    StandardMaterial,
    View3D,
)

OUT_PATH = Path(__file__).resolve().parent / "h4_1_scene_benchmarks.json"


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


def bench_python_scales() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for n in (1, 100, 1000, 10000):
        t0 = time.perf_counter()
        geom = BoxGeometry(0.5, 0.5, 0.5)
        mat = StandardMaterial(color="#7c5cfc")
        grp = Group(id="parent-grp")
        for i in range(n):
            grp.add(
                Mesh(
                    geom,
                    mat,
                    position=((i % 100) * 0.7, 0.0, (i // 100) * 0.7),
                    id=f"bm-{i}",
                )
            )
        scene = Scene(AmbientLight(), DirectionalLight(), grp)
        t_construct = (time.perf_counter() - t0) * 1000.0

        t1 = time.perf_counter()
        spec = scene.to_spec()
        t_serialize = (time.perf_counter() - t1) * 1000.0

        # Incremental child transform + parent transform emit timings
        view = View3D(scene=scene, camera=PerspectiveCamera())
        scope = pf.Scope()
        emitted: list[dict[str, Any]] = []
        view._bind_reactive_to_scope("bv", scope, emitted.extend)

        inc_samples: list[float] = []
        target_mesh = grp.children[0]
        for k in range(25):
            ta = time.perf_counter()
            target_mesh.position = (float(k), 0.5, 0.0)
            inc_samples.append((time.perf_counter() - ta) * 1000.0)

        grp_samples: list[float] = []
        for k in range(25):
            ta = time.perf_counter()
            grp.rotation = (0.0, 0.05 * k, 0.0)
            grp_samples.append((time.perf_counter() - ta) * 1000.0)

        td0 = time.perf_counter()
        scene.dispose()
        scope.dispose()
        t_dispose = (time.perf_counter() - td0) * 1000.0

        rows.append(
            {
                "mesh_count": n,
                "python_construct_ms": round(t_construct, 3),
                "python_serialize_ms": round(t_serialize, 3),
                "spec_bytes": len(json.dumps(spec).encode("utf-8")),
                "python_child_transform_emit": _stats(inc_samples),
                "python_parent_transform_emit": _stats(grp_samples),
                "python_dispose_ms": round(t_dispose, 3),
            }
        )
    return rows


def bench_browser_scene_scale(mesh_count: int) -> dict[str, Any]:
    import importlib.util
    import sys
    import tempfile

    assert resolve_pyodide_dir() is not None
    assert resolve_three_dir() is not None

    with tempfile.TemporaryDirectory() as tmp:
        app_path = Path(tmp) / f"bench_app_{mesh_count}.py"
        app_path.write_text(
            f'''
import pyfront as pf
from pyfront.graphics3d import (
    AmbientLight,
    BoxGeometry,
    BufferGeometry,
    DirectionalLight,
    Group,
    Mesh,
    PerspectiveCamera,
    Scene,
    StandardMaterial,
    View3D,
)

app = pf.App(title="H4.1 Bench {mesh_count}")

@app.page("/")
def home() -> pf.VNode:
    geom = BoxGeometry(0.4, 0.4, 0.4, id="bench-shared-box")
    mat = StandardMaterial(color="#8B5CF6", id="bench-shared-mat")
    grp = Group(id="bench-grp")
    for i in range({mesh_count}):
        grp.add(
            Mesh(
                geom,
                mat,
                position=((i % 50) * 0.6, (i // 2500) * 0.6, ((i // 50) % 50) * 0.6),
                id=f"bm-{{i}}",
            )
        )
    custom = BufferGeometry(
        positions=(0.0, 1.0, 0.0, -0.5, 0.0, 0.5, 0.5, 0.0, 0.5),
        indices=(0, 1, 2),
        id="bench-custom",
    )
    custom_mesh = Mesh(custom, mat, position=(-2.0, 0.0, 0.0), id="bench-custom-mesh")
    scene = Scene(AmbientLight(), DirectionalLight(), grp, custom_mesh)
    view = View3D(
        scene=scene,
        camera=PerspectiveCamera(position=(12.0, 10.0, 18.0)),
        width=640,
        height=400,
        test_id="bench-view",
    )
    first_mesh = grp.children[0]
    step = pf.state(0)
    show_v = pf.state(True)

    def _move_child(_e=None) -> None:
        nx = step.peek() + 1
        step.set(nx)
        first_mesh.position = (float(nx % 5), 0.5, 0.0)

    def _rot_parent(_e=None) -> None:
        nx = step.peek() + 1
        step.set(nx)
        grp.rotation = (0.0, (nx % 12) * 0.1, 0.0)

    def _upload_buf(_e=None) -> None:
        nx = (step.peek() % 4) + 1
        step.set(nx)
        custom.update_attribute(
            "position",
            (0.0, 1.0 + nx * 0.2, 0.0, -0.6, 0.0, 0.5, 0.6, 0.0, 0.5),
            3,
        )

    return pf.Page(
        pf.Row(
            pf.Button("Child", test_id="btn-c", on_click=_move_child),
            pf.Button("Parent", test_id="btn-p", on_click=_rot_parent),
            pf.Button("Buf", test_id="btn-b", on_click=_upload_buf),
            pf.Button(
                "Dispose",
                test_id="btn-d",
                on_click=lambda _e: show_v.set(False),
            ),
        ),
        pf.Show(view, when=show_v),
    )
''',
            encoding="utf-8",
        )
        mod_name = f"bench_h4_1_scale_{mesh_count}"
        spec = importlib.util.spec_from_file_location(mod_name, app_path)
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        sys.modules[mod_name] = mod
        spec.loader.exec_module(mod)
        try:
            with _serve(mod.app) as base_url, sync_playwright() as p:
                b = p.chromium.launch(headless=True)
                page = b.new_page()
                page.goto(base_url, wait_until="domcontentloaded")
                page.wait_for_function(
                    "() => Object.values(window.__PYFRONT_3D__ || {}).some("
                    "s => s.initialized && s.demandRenders >= 1)",
                    timeout=90000,
                )
                vid = page.evaluate("() => Object.keys(window.__PYFRONT_3D__)[0]")
                init_stats = page.evaluate("(id) => window.__PYFRONT_3D__[id]", vid)
                rt_timings = page.evaluate("() => window.__PYFRONT_RUNTIME__?.timings || {}")

                child_e2e: list[float] = []
                child_render: list[float] = []
                for _ in range(7):
                    prev = page.evaluate("(id) => window.__PYFRONT_3D__[id].demandRenders", vid)
                    t0 = time.perf_counter()
                    page.get_by_test_id("btn-c").click()
                    page.wait_for_function(
                        "(args) => window.__PYFRONT_3D__[args.id].demandRenders > args.p",
                        arg={"id": vid, "p": prev},
                        timeout=10000,
                    )
                    child_e2e.append((time.perf_counter() - t0) * 1000.0)
                    st = page.evaluate("(id) => window.__PYFRONT_3D__[id].lastPatchStats", vid)
                    child_render.append(float(st.get("applyToRenderMs", 0.0)))

                parent_e2e: list[float] = []
                for _ in range(7):
                    prev = page.evaluate("(id) => window.__PYFRONT_3D__[id].demandRenders", vid)
                    t0 = time.perf_counter()
                    page.get_by_test_id("btn-p").click()
                    page.wait_for_function(
                        "(args) => window.__PYFRONT_3D__[args.id].demandRenders > args.p",
                        arg={"id": vid, "p": prev},
                        timeout=10000,
                    )
                    parent_e2e.append((time.perf_counter() - t0) * 1000.0)

                buf_e2e: list[float] = []
                for _ in range(5):
                    prev = page.evaluate("(id) => window.__PYFRONT_3D__[id].demandRenders", vid)
                    t0 = time.perf_counter()
                    page.get_by_test_id("btn-b").click()
                    page.wait_for_function(
                        "(args) => window.__PYFRONT_3D__[args.id].demandRenders > args.p",
                        arg={"id": vid, "p": prev},
                        timeout=10000,
                    )
                    buf_e2e.append((time.perf_counter() - t0) * 1000.0)

                heap_mb = page.evaluate(
                    "() => performance.memory ? "
                    "+(performance.memory.usedJSHeapSize / 1048576).toFixed(2) : null"
                )
                td0 = time.perf_counter()
                page.get_by_test_id("btn-d").click()
                page.wait_for_function(
                    "(id) => window.__PYFRONT_3D__[id].disposed === true",
                    arg=vid,
                    timeout=10000,
                )
                dispose_e2e_ms = round((time.perf_counter() - td0) * 1000.0, 2)
                b.close()
                return {
                    "mesh_count": mesh_count,
                    "pyodide_boot_ms": round(float(rt_timings.get("pyodideBootMs", 0.0)), 2),
                    "worker_app_mount_ms": round(float(rt_timings.get("appMountMs", 0.0)), 2),
                    "webgl_init_ms": round(float(init_stats.get("webglInitMs", 0.0)), 2),
                    "first_render_ms": round(float(init_stats.get("firstRenderMs", 0.0)), 2),
                    "geometries_gpu": init_stats.get("geometries"),
                    "draw_calls": init_stats.get("drawCalls"),
                    "child_update_pw": _stats(child_e2e),
                    "child_apply_to_render_js": _stats(child_render),
                    "parent_update_pw": _stats(parent_e2e),
                    "binary_buf_upload_pw": _stats(buf_e2e),
                    "dispose_e2e_ms": dispose_e2e_ms,
                    "js_heap_mb": heap_mb,
                }
        finally:
            sys.modules.pop(mod_name, None)


def main() -> None:
    out = {
        "python_scales": bench_python_scales(),
        "browser_scales": [bench_browser_scene_scale(n) for n in (1, 100, 1000, 10000)],
    }
    OUT_PATH.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
