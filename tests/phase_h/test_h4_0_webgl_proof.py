"""Phase H4.0 Tests: Self-hosted Three.js 0.187.0 verification & Python-to-WebGL cube proof."""

from __future__ import annotations

import shutil
import socket
import tarfile
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx
import pytest
import uvicorn
from starlette.testclient import TestClient

import pyfront as pf
from pyfront.browser_runtime.assets import (
    THREE_FILE_SHA256,
    THREE_VERSION,
    collect_runtime_client_package,
    fetch_three_runtime,
    resolve_pyodide_dir,
    resolve_three_dir,
    verify_three_runtime,
)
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


@contextmanager
def _serve_py_app(app_obj: pf.App) -> Iterator[str]:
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


@pytest.mark.runtime_assets
def test_three_runtime_verify_and_tamper_rejection(tmp_path: Path) -> None:
    three_dir = resolve_three_dir()
    if three_dir is None:
        pytest.skip("Self-hosted Three.js 0.187.0 assets not present.")

    ok, errs = verify_three_runtime(three_dir)
    assert ok, errs

    # Tamper detection on copied runtime files
    copy_dir = tmp_path / "three_copy"
    shutil.copytree(three_dir, copy_dir)
    ok_copy, _ = verify_three_runtime(copy_dir)
    assert ok_copy
    target = copy_dir / "build" / "three.module.js"
    target.write_bytes(target.read_bytes() + b"\n// tampered")
    bad_ok, bad_errs = verify_three_runtime(copy_dir)
    assert not bad_ok
    assert any("three.module.js" in e for e in bad_errs)

    # Local tampered archive SHA-512 rejection
    bad_tgz = tmp_path / "bad-three.tgz"
    with tarfile.open(bad_tgz, "w:gz") as tf:
        p = tmp_path / "dummy.txt"
        p.write_text("bad", encoding="utf-8")
        tf.add(p, arcname="package/LICENSE")
    with pytest.raises(RuntimeError, match="SHA-512"):
        fetch_three_runtime(dest=tmp_path / "out", from_archive=bad_tgz)

    # Nested runtime client files include graphics3d package
    client_files = collect_runtime_client_package()
    assert "pyfront/graphics3d/__init__.py" in client_files
    assert "pyfront/graphics3d/core.py" in client_files

    # ASGI static asset route resolves addon `'three'` imports cleanly while preserving disk SHA-256
    app = pf.App(title="H4 Three Asset Check")

    @app.page("/")
    def home() -> pf.VNode:
        return pf.Page(pf.Heading("Asset Check"))

    client = TestClient(app.asgi_app)
    resp_mod = client.get(f"/_pyfront/three/{THREE_VERSION}/build/three.module.js")
    assert resp_mod.status_code == 200
    assert "javascript" in resp_mod.headers["content-type"]

    resp_orbit = client.get(
        f"/_pyfront/three/{THREE_VERSION}/examples/jsm/controls/OrbitControls.js"
    )
    assert resp_orbit.status_code == 200
    assert f"/_pyfront/three/{THREE_VERSION}/build/three.module.js" in resp_orbit.text

    assert client.get(f"/_pyfront/three/{THREE_VERSION}/../secrets.py").status_code == 404
    assert len(THREE_FILE_SHA256) == 9


def test_h4_0_python_scene_specs_and_incremental_patches() -> None:
    rot = pf.state((0.0, 0.0, 0.0))
    col = pf.state("#7C5CFC")
    mat = StandardMaterial(color=col, roughness=0.4, metalness=0.2, id="mat_cube")
    cube = Mesh(
        geometry=BoxGeometry(1.0, 1.0, 1.0, id="box_1"),
        material=mat,
        position=(0.0, 0.5, 0.0),
        rotation=rot,
        id="cube_mesh",
    )
    scene = Scene(
        AmbientLight(intensity=0.5),
        DirectionalLight(intensity=1.4, position=(4, 6, 5)),
        cube,
        background="#0f172a",
    )
    cam = PerspectiveCamera(fov=45, position=(3.5, 2.5, 4.5), target=(0, 0.5, 0))
    view = View3D(scene=scene, camera=cam, width=640, height=400, test_id="v3d")

    emitted: list[dict[str, Any]] = []
    scope = pf.Scope()
    spec = view._bind_reactive_to_scope("n_v3d", scope, emitted.extend)
    assert spec["scene"]["background"] == "#0f172a"
    assert spec["camera"]["fov"] == 45.0
    assert len(spec["scene"]["objects"]) == 3

    rot.set((0.3, 0.9, 0.0))
    assert any(op["op"] == "update_object" and op["object_id"] == "cube_mesh" for op in emitted)

    emitted.clear()
    col.set("#22C55E")
    assert emitted == [
        {
            "op": "update_material",
            "material_id": "mat_cube",
            "props": {"color": "#22C55E"},
            "view_id": "n_v3d",
        }
    ]

    emitted.clear()
    scope.dispose()
    assert emitted == [{"op": "dispose", "view_id": "n_v3d"}]

    with pytest.raises(ValueError, match="positive"):
        BoxGeometry(0, 1, 1)
    with pytest.raises(ValueError, match="near < far"):
        PerspectiveCamera(near=10, far=5)


@pytest.mark.browser
def test_h4_0_webgl_cube_render_resize_demand_and_cleanup_e2e(tmp_path: Path) -> None:
    if resolve_pyodide_dir() is None or resolve_three_dir() is None:
        pytest.skip("Pyodide or Three.js 0.187.0 runtime assets missing.")
    pw = pytest.importorskip("playwright.sync_api")

    app_file = tmp_path / "h4_0_cube_app.py"
    app_file.write_text(
        '''
import pyfront as pf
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

app = pf.App(title="PyFront H4.0 WebGL Cube Proof", debug=True)

@app.page("/")
def home() -> pf.VNode:
    rot = pf.state((0.4, 0.6, 0.0))
    color = pf.state("#8B5CF6")
    show_view = pf.state(True)
    paused = pf.state(False)
    box_width = pf.state(640)
    ready_count = pf.state(0)

    cube = Mesh(
        geometry=BoxGeometry(1.5, 1.5, 1.5),
        material=StandardMaterial(color=color, roughness=0.45, metalness=0.15),
        rotation=rot,
        id="hero-cube",
    )
    scene = Scene(
        AmbientLight(intensity=0.65),
        DirectionalLight(intensity=1.5, position=(4.0, 6.0, 5.0)),
        cube,
        background="#0F172A",
    )
    cam = PerspectiveCamera(fov=45, position=(3.2, 2.4, 4.0), target=(0.0, 0.0, 0.0))
    view = View3D(
        scene=scene,
        camera=cam,
        width=640,
        height=360,
        responsive=True,
        test_id="h4-view3d",
        on_ready=lambda _ev: ready_count.set(ready_count.peek() + 1),
    )

    def _toggle_pause(_ev=None) -> None:
        nxt = not paused.peek()
        paused.set(nxt)
        if nxt:
            view.pause()
        else:
            view.resume()

    return pf.Page(
        pf.Column(
            pf.Heading("PyFront H4.0 WebGL Proof"),
            pf.Row(
                pf.Button(
                    "Rotate Cube",
                    test_id="btn-rotate",
                    on_click=lambda _e: rot.set((rot.peek()[0] + 0.5, rot.peek()[1] + 0.7, 0.2)),
                ),
                pf.Button(
                    "Color Emerald",
                    test_id="btn-color",
                    on_click=lambda _e: color.set("#22C55E"),
                ),
                pf.Button("Toggle Pause", test_id="btn-pause", on_click=_toggle_pause),
                pf.Button(
                    "Narrow Box",
                    test_id="btn-resize",
                    on_click=lambda _e: box_width.set(360),
                ),
                pf.Button(
                    "Toggle View",
                    test_id="btn-toggle-view",
                    on_click=lambda _e: show_view.set(not show_view.peek()),
                ),
            ),
            pf.Container(
                pf.Show(view, when=show_view),
                style=lambda: {"width": f"{box_width.value}px", "height": "360px"},
            ),
            pf.Text(
                lambda: f"ready={ready_count.value} paused={paused.value} width={box_width.value}",
                test_id="h4-status",
            ),
        )
    )
''',
        encoding="utf-8",
    )

    import importlib.util
    import sys

    spec = importlib.util.spec_from_file_location("h4_0_cube_app", app_file)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["h4_0_cube_app"] = mod
    spec.loader.exec_module(mod)

    try:
        with _serve_py_app(mod.app) as base_url, pw.sync_playwright() as p:
            b = p.chromium.launch(headless=True)
            page = b.new_page()
            console_errors: list[str] = []
            external_reqs: list[str] = []
            backend_local_reqs: list[str] = []
            ready_flag = False
            page.on("pageerror", lambda e: console_errors.append(str(e)))
            page.on(
                "console",
                lambda m: console_errors.append(m.text) if m.type == "error" else None,
            )

            def _on_req(req: Any) -> None:
                u = req.url
                if not u.startswith((base_url, "data:", "blob:")):
                    external_reqs.append(u)
                if ready_flag and not u.startswith(("data:", "blob:")):
                    backend_local_reqs.append(u)

            page.on("request", _on_req)
            page.goto(base_url, wait_until="domcontentloaded")
            page.wait_for_function(
                "() => window.__PYFRONT_RUNTIME__?.lifecycle === 'ready'",
                timeout=45000,
            )
            page.wait_for_function(
                "() => { const r = window.__PYFRONT_3D__ || {}; "
                "return Object.values(r).some(s => s.initialized && s.demandRenders >= 1); }",
                timeout=20000,
            )
            page.wait_for_function(
                "() => document.querySelector('[data-testid=\"h4-status\"]')"
                "?.textContent.includes('ready=1')",
                timeout=10000,
            )
            ready_flag = True

            # Verify zero CDN/external requests and genuine WebGL cube pixels (not flat fill)
            assert external_reqs == []
            snap1 = page.evaluate(
                """() => {
                    const entry = Object.entries(window.__PYFRONT_3D__)[0];
                    const canvas = document.querySelector("[data-testid='h4-view3d'] canvas");
                    const gl = canvas.getContext("webgl2") || canvas.getContext("webgl");
                    const cw = gl.drawingBufferWidth, ch = gl.drawingBufferHeight;
                    const px = new Uint8Array(4);
                    gl.readPixels(
                        Math.floor(cw / 2), Math.floor(ch / 2), 1, 1,
                        gl.RGBA, gl.UNSIGNED_BYTE, px,
                    );
                    const bg = new Uint8Array(4);
                    gl.readPixels(4, 4, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, bg);
                    return {
                        viewId: entry[0], stats: entry[1],
                        center: Array.from(px), bg: Array.from(bg),
                    };
                }"""
            )
            assert snap1["stats"]["threeVersion"] == "0.187.0"
            assert snap1["stats"]["webglVersion"] in (1, 2)
            assert snap1["stats"]["drawCalls"] >= 1
            assert snap1["stats"]["triangles"] >= 12
            assert snap1["center"][:3] != snap1["bg"][:3], (
                f"Expected rendered cube center pixel != background {snap1}"
            )

            # Verify demand rendering does not idle-spin while static
            renders_before_idle = snap1["stats"]["demandRenders"]
            page.wait_for_timeout(400)
            renders_after_idle = page.evaluate(
                "(vid) => window.__PYFRONT_3D__[vid].demandRenders", snap1["viewId"]
            )
            assert renders_after_idle == renders_before_idle

            # Incremental Python rotation & color update (changes pixels, 0 backend reqs)
            page.get_by_test_id("btn-color").click()
            page.get_by_test_id("btn-rotate").click()
            page.wait_for_function(
                "(args) => window.__PYFRONT_3D__[args.vid].demandRenders > args.prev",
                arg={"vid": snap1["viewId"], "prev": renders_after_idle},
                timeout=5000,
            )
            center_after_color = page.evaluate(
                """() => {
                    const canvas = document.querySelector("[data-testid='h4-view3d'] canvas");
                    const gl = canvas.getContext("webgl2") || canvas.getContext("webgl");
                    const px = new Uint8Array(4);
                    const cx = Math.floor(gl.drawingBufferWidth / 2);
                    const cy = Math.floor(gl.drawingBufferHeight / 2);
                    gl.readPixels(cx, cy, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px);
                    return Array.from(px);
                }"""
            )
            assert center_after_color[1] > center_after_color[0], (
                f"Expected green-dominant pixel after emerald change, got {center_after_color}"
            )
            assert backend_local_reqs == []

            # Resize viewport container -> renderer dimensions and camera aspect update accurately
            page.get_by_test_id("btn-resize").click()
            page.wait_for_function(
                "(vid) => window.__PYFRONT_3D__[vid].width <= 370",
                arg=snap1["viewId"],
                timeout=8000,
            )
            resized_stats = page.evaluate(
                "(vid) => window.__PYFRONT_3D__[vid]", snap1["viewId"]
            )
            ratio = resized_stats["width"] / resized_stats["height"]
            assert abs(resized_stats["aspect"] - ratio) < 0.02

            # Pause / Resume
            page.get_by_test_id("btn-pause").click()
            page.wait_for_function(
                "(vid) => window.__PYFRONT_3D__[vid].paused === true",
                arg=snap1["viewId"],
                timeout=5000,
            )
            r_paused = page.evaluate(
                "(vid) => window.__PYFRONT_3D__[vid].demandRenders", snap1["viewId"]
            )
            page.get_by_test_id("btn-rotate").click()
            page.wait_for_timeout(150)
            assert page.evaluate(
                "(vid) => window.__PYFRONT_3D__[vid].demandRenders", snap1["viewId"]
            ) == r_paused
            page.get_by_test_id("btn-pause").click()
            page.wait_for_function(
                "(vid) => window.__PYFRONT_3D__[vid].paused === false",
                arg=snap1["viewId"],
                timeout=5000,
            )

            # Unmount View3D -> disposes Three.js renderer and cleans canvas
            page.get_by_test_id("btn-toggle-view").click()
            page.wait_for_function(
                "(vid) => window.__PYFRONT_3D__[vid].disposed === true",
                arg=snap1["viewId"],
                timeout=8000,
            )
            assert page.locator("[data-testid='h4-view3d']").count() == 0
            assert console_errors == []
            b.close()
    finally:
        sys.modules.pop("h4_0_cube_app", None)


@pytest.mark.browser
def test_h4_0_webgl_unavailable_fallback_e2e(tmp_path: Path) -> None:
    if resolve_pyodide_dir() is None or resolve_three_dir() is None:
        pytest.skip("Pyodide or Three.js 0.187.0 runtime assets missing.")
    pw = pytest.importorskip("playwright.sync_api")

    app_file = tmp_path / "h4_0_fallback_app.py"
    app_file.write_text(
        '''
import pyfront as pf
from pyfront.graphics3d import BoxGeometry, Mesh, Scene, StandardMaterial, View3D

app = pf.App(title="H4.0 Fallback", debug=True)

@app.page("/")
def home() -> pf.VNode:
    err_msg = pf.state("none")
    view = View3D(
        scene=Scene(Mesh(BoxGeometry(), StandardMaterial())),
        test_id="fallback-view",
        on_error=lambda ev: err_msg.set(str(ev.get("message", "err"))),
    )
    return pf.Page(
        pf.Column(
            view,
            pf.Text(lambda: f"err={err_msg.value}", test_id="fb-status"),
        )
    )
''',
        encoding="utf-8",
    )

    import importlib.util
    import sys

    spec = importlib.util.spec_from_file_location("h4_0_fallback_app", app_file)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["h4_0_fallback_app"] = mod
    spec.loader.exec_module(mod)

    try:
        with _serve_py_app(mod.app) as base_url, pw.sync_playwright() as p:
            b = p.chromium.launch(headless=True)
            ctx = b.new_context()
            page = ctx.new_page()
            page.add_init_script(
                """
                const origGetContext = HTMLCanvasElement.prototype.getContext;
                HTMLCanvasElement.prototype.getContext = function(type, ...args) {
                  if (type === "webgl" || type === "webgl2" || type === "experimental-webgl") {
                    return null;
                  }
                  return origGetContext.call(this, type, ...args);
                };
                """
            )
            page.goto(base_url, wait_until="domcontentloaded")
            page.wait_for_selector(".pf-3d-fallback", timeout=40000)
            page.wait_for_function(
                "() => { const el = document.querySelector('[data-testid=\"fb-status\"]'); "
                "return el && !el.textContent.endsWith('err=none'); }",
                timeout=10000,
            )
            assert "3D WebGL Viewport Unavailable" in page.locator(".pf-3d-fallback").inner_text()
            b.close()
    finally:
        sys.modules.pop("h4_0_fallback_app", None)
