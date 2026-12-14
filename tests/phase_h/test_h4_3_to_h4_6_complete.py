"""Phase H4.3–H4.6 Tests: Cameras, Controls, Raycasting, GLTF/Textures, Animation & Instancing."""

from __future__ import annotations

import importlib.util
import math
import socket
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx
import pytest
import uvicorn

import pyfront as pf
from pyfront.cli.main import main as cli_main
from pyfront.graphics3d import (
    AmbientLight,
    Animation3D,
    AnimationClip3D,
    BoxGeometry,
    DirectionalLight,
    InstancedMesh,
    KeyframeTrack3D,
    Mesh,
    Model3D,
    OrbitControls,
    OrthographicCamera,
    PerspectiveCamera,
    Ray3,
    Scene,
    Selection3D,
    StandardMaterial,
    Texture,
    TransformControls,
    View3D,
    load_gltf,
    make_minimal_glb,
    raycast_scene,
)


@contextmanager
def _serve_app(app_obj: pf.App) -> Iterator[str]:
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


@contextmanager
def _serve_file(rel_path: str, mod_name: str, tmp_path: Path) -> Iterator[str]:
    src = Path(__file__).resolve().parents[2] / rel_path
    app_copy = tmp_path / f"{mod_name}.py"
    app_copy.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
    spec = importlib.util.spec_from_file_location(mod_name, app_copy)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    try:
        with _serve_app(mod.app) as base:
            yield base
    finally:
        sys.modules.pop(mod_name, None)


def test_h4_3_cameras_and_controls_unit() -> None:
    with pytest.raises(ValueError, match="fov"):
        PerspectiveCamera(fov=185.0)
    with pytest.raises(ValueError, match="zoom"):
        OrthographicCamera(zoom=0.0)
    with pytest.raises(ValueError, match="right > left"):
        OrthographicCamera(left=2.0, right=1.0)
    with pytest.raises(ValueError, match="max_distance"):
        OrbitControls(min_distance=10.0, max_distance=5.0)
    with pytest.raises(ValueError, match="mode"):
        TransformControls(mode="shear")  # type: ignore[arg-type]

    box = Mesh(BoxGeometry(2.0, 2.0, 2.0), StandardMaterial(), position=(3.0, 0.0, -2.0))
    pcam = PerspectiveCamera(fov=45.0, position=(0.0, 0.0, 10.0))
    pcam.fit_object(box)
    assert abs(pcam.target[0] - 3.0) < 1e-6
    assert abs(pcam.target[2] - (-2.0)) < 1e-6

    ocam = OrthographicCamera(frustum_height=6.0)
    orbit = OrbitControls(damping_factor=0.1, min_distance=1.0, max_distance=50.0)
    tc = TransformControls(object=box, mode="translate")
    scene = Scene(box)
    view = View3D(scene=scene, camera=pcam, controls=orbit, transform_controls=tc)

    ops: list[dict[str, Any]] = []
    scope = pf.Scope()
    view._bind_reactive_to_scope("v3d_cam", scope, ops.extend)
    ops.clear()

    view.camera = ocam
    orbit.auto_rotate = True
    tc.mode = "rotate"
    ocam.zoom = 1.5
    assert [o["op"] for o in ops] == [
        "set_camera",
        "update_orbit_controls",
        "update_transform_controls",
        "update_camera",
    ]
    assert ops[0]["camera"]["kind"] == "orthographic"
    assert ops[1]["props"] == {"auto_rotate": True}
    assert ops[2]["props"] == {"mode": "rotate"}
    assert ops[3]["zoom"] == 1.5
    scope.dispose()


def test_h4_4_ray3_raycast_scene_and_selection_unit() -> None:
    ray = Ray3(origin=(0.0, 0.0, 5.0), direction=(0.0, 0.0, -1.0))
    sphere_hit = ray.intersect_sphere(center=(0.0, 0.0, 0.0), radius=1.0)
    assert sphere_hit is not None
    dist, pt, norm = sphere_hit
    assert abs(dist - 4.0) < 1e-6
    assert pt.approx_eq((0.0, 0.0, 1.0))
    assert norm.approx_eq((0.0, 0.0, 1.0))

    near_box = Mesh(
        BoxGeometry(1.0, 1.0, 1.0), StandardMaterial(), position=(0.0, 0.0, 2.0), id="near"
    )
    far_box = Mesh(
        BoxGeometry(1.0, 1.0, 1.0), StandardMaterial(), position=(0.0, 0.0, -2.0), id="far"
    )
    hidden_box = Mesh(
        BoxGeometry(1.0, 1.0, 1.0),
        StandardMaterial(),
        position=(0.0, 0.0, 3.0),
        pickable=False,
        id="skip",
    )
    scene = Scene(far_box, near_box, hidden_box)
    hits = raycast_scene(scene, (0.0, 0.0, 6.0), (0.0, 0.0, -1.0))
    assert [h.object_id for h in hits] == ["near", "far"]

    sel = Selection3D(multi=True)
    sel.toggle(near_box)
    sel.toggle(far_box)
    assert sel.selected_ids.value == ("near", "far")
    sel.toggle(near_box)
    assert sel.selected_ids.value == ("far",)
    sel.clear()
    assert sel.primary_id is None


def test_h4_5_assets_gltf_texture_and_security_unit(tmp_path: Path) -> None:
    tex = Texture.from_bytes(b"\x89PNG\r\n\x1a\nfakepng", mime_type="image/png")
    assert tex.source is not None and tex.source.startswith("data:image/png;base64,")
    assert Texture.from_file("/assets/wood.png").source == "/assets/wood.png"

    with pytest.raises(ValueError, match="traversal"):
        Model3D.from_file("../outside.glb")
    with pytest.raises(ValueError, match="disallowed"):
        load_gltf("https://cdn.example.com/evil.glb")

    glb = make_minimal_glb()
    assert glb[:4] == b"glTF"
    model = Model3D.from_bytes(glb, id="unit-glb")
    assert model.to_spec()["has_binary"] is True

    # Test project /assets/ serving & traversal blocking
    assets_dir = tmp_path / "assets"
    assets_dir.mkdir()
    (assets_dir / "crate.glb").write_bytes(glb)
    (tmp_path / "secret.txt").write_text("TOP_SECRET", encoding="utf-8")

    app = pf.App(title="Asset Route Test", assets_dir=assets_dir)

    @app.page("/")
    def index() -> pf.VNode:
        return pf.Page(pf.Text("ok"))

    with _serve_app(app) as base_url:
        r_ok = httpx.get(f"{base_url}/assets/crate.glb", timeout=5.0)
        assert r_ok.status_code == 200
        assert r_ok.content == glb
        assert r_ok.headers["x-content-type-options"] == "nosniff"
        r_dot = httpx.get(f"{base_url}/assets/.env", timeout=5.0)
        assert r_dot.status_code == 404
        r_trav = httpx.get(f"{base_url}/assets/%2e%2e/secret.txt", timeout=5.0)
        assert r_trav.status_code == 404


def test_h4_6_animation_and_instanced_mesh_unit() -> None:
    cube = Mesh(BoxGeometry(), StandardMaterial(id="a-mat"), id="a-cube")
    t1 = KeyframeTrack3D(cube, "position", [(0.0, (0, 0, 0)), (1.0, (2, 0, 0))])
    t2 = KeyframeTrack3D(cube.material, "roughness", [(0.0, 0.2), (1.0, 0.9)])
    assert t1.target_kind == "object"
    assert t2.target_kind == "material"
    with pytest.raises(ValueError, match="monotonically"):
        KeyframeTrack3D(cube, "position", [(1.0, (0, 0, 0)), (0.5, (1, 0, 0))])

    clip = AnimationClip3D("MoveAndRough", [t1, t2])
    anim = Animation3D(clip, loop="pingpong", repetitions=2, speed=1.5)
    assert anim.to_spec()["loop"] == "pingpong"

    inst = InstancedMesh(BoxGeometry(0.5, 0.5, 0.5), StandardMaterial(), count=2000, id="u-inst")
    inst.set_transform_at(1999, position=(5.0, 1.0, -3.0), scale=(2.0, 2.0, 2.0))
    inst.set_color_at(0, "#22c55e")
    header, payload = inst._pack_binary()
    assert header == {"count": 2000, "has_colors": True}
    assert len(payload) == 2000 * 64 + 2000 * 12


@pytest.mark.browser
def test_h4_3_to_h4_6_interactive_playground_browser_e2e(tmp_path: Path) -> None:
    pw = pytest.importorskip("playwright.sync_api")
    assert cli_main(["check", "examples/3d-interactive-playground/app.py"]) == 0

    with (
        _serve_file("examples/3d-interactive-playground/app.py", "h4_pg_app", tmp_path) as base_url,
        pw.sync_playwright() as p,
    ):
        b = p.chromium.launch(headless=True)
        page = b.new_page()
        console_errors: list[str] = []
        backend_reqs: list[str] = []
        ready_flag = False
        page.on("pageerror", lambda e: console_errors.append(str(e)))
        page.on(
            "console",
            lambda m: console_errors.append(m.text) if m.type == "error" else None,
        )
        page.on(
            "request",
            lambda req: backend_reqs.append(req.url)
            if ready_flag and not req.url.startswith(("data:", "blob:"))
            else None,
        )

        page.goto(base_url, wait_until="domcontentloaded")
        page.wait_for_function(
            "() => Object.values(window.__PYFRONT_3D__ || {}).some("
            "s => s.initialized && s.demandRenders >= 1)",
            timeout=45000,
        )
        # Wait for async binary GLB model load as well
        page.wait_for_function(
            "() => document.querySelector('[data-testid=\"pg-model\"]')"
            "?.textContent.includes('meshes=1')",
            timeout=15000,
        )
        ready_flag = True

        vid = page.evaluate("() => Object.keys(window.__PYFRONT_3D__)[0]")

        # Verify H4.5 GLB Model + H4.6 InstancedMesh (250 cubes) + Anim rAF progress
        init_st = page.evaluate(
            """(vid) => {
                const ins = window.__PYFRONT_3D_INSPECT__[vid];
                return {
                    cam: ins.getCameraState(),
                    orbit: ins.getOrbitControlsState(),
                    model: ins.getModelState('pg-glb-model'),
                    inst: ins.getInstancedMeshState('pg-inst-grid'),
                    sphereY0: ins.getObjectState('pg-orbit-sphere').position[1],
                };
            }""",
            vid,
        )
        assert init_st["cam"]["type"] == "perspective"
        assert init_st["orbit"]["enableDamping"] is True
        assert init_st["model"]["status"] == "loaded"
        assert init_st["model"]["meshCount"] == 1
        assert init_st["inst"]["count"] == 250
        assert init_st["inst"]["hasColor"] is True

        # Wait ~250ms -> verify 60fps browser Animation3D moves sphere without backend requests
        time.sleep(0.28)
        sphere_y1 = page.evaluate(
            "(v) => window.__PYFRONT_3D_INSPECT__[v].getObjectState('pg-orbit-sphere').position[1]",
            vid,
        )
        assert sphere_y1 != init_st["sphereY0"]
        assert backend_reqs == []

        # Test H4.4 Raycast click on Cube (left of center) & Sphere (right of center) + Miss
        box = page.locator("[data-testid='pg-view3d'] canvas").bounding_box()
        assert box is not None
        # Pause animation, then click exact projected cube center
        page.get_by_test_id("btn-pause").click()
        page.wait_for_timeout(120)
        cube_pt = page.evaluate(
            "(v) => window.__PYFRONT_3D_INSPECT__[v].projectPoint(-1.2, 0.75, 0.0)",
            vid,
        )
        page.mouse.click(cube_pt["x"], cube_pt["y"])
        page.wait_for_function(
            "() => document.querySelector('[data-testid=\"pg-picked\"]')"
            "?.textContent.includes('pg-hero-cube')",
            timeout=5000,
        )

        # Click top-left sky corner -> pointer miss
        page.mouse.click(box["x"] + 8, box["y"] + 8)
        page.wait_for_function(
            "() => document.querySelector('[data-testid=\"pg-picked\"]')"
            "?.textContent.includes('background miss')",
            timeout=5000,
        )

        # Test H4.3 OrbitControls mouse drag changes camera position cleanly without firing click
        cam_before = page.evaluate(
            "(v) => window.__PYFRONT_3D_INSPECT__[v].getCameraState().position", vid
        )
        cx, cy = box["x"] + box["width"] * 0.5, box["y"] + box["height"] * 0.5
        page.mouse.move(cx, cy)
        page.mouse.down()
        page.mouse.move(cx + 90, cy - 30, steps=6)
        page.mouse.up()
        page.wait_for_timeout(120)
        cam_after = page.evaluate(
            "(v) => window.__PYFRONT_3D_INSPECT__[v].getCameraState().position", vid
        )
        assert math.dist(cam_before, cam_after) > 0.2

        # Switch Perspective -> Orthographic camera live
        page.get_by_test_id("btn-toggle-cam").click()
        page.wait_for_function(
            f"() => window.__PYFRONT_3D_INSPECT__['{vid}']"
            ".getCameraState().type === 'orthographic'",
            timeout=5000,
        )

        # Cycle TransformControls gizmo on
        page.get_by_test_id("btn-gizmo").click()
        page.wait_for_function(
            f"() => window.__PYFRONT_3D_INSPECT__['{vid}']"
            ".getTransformControlsState()?.attachedId === 'pg-hero-cube'",
            timeout=5000,
        )

        assert console_errors == []
        assert backend_reqs == []
        b.close()


@pytest.mark.browser
def test_h4_5_http_served_assets_glb_and_texture_browser_e2e(tmp_path: Path) -> None:
    pw = pytest.importorskip("playwright.sync_api")
    assets_dir = tmp_path / "assets"
    assets_dir.mkdir()
    (assets_dir / "served_model.glb").write_bytes(make_minimal_glb(), )
    # Valid 1x1 red PNG
    png_1x1 = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
        b"\x00\x00\x03\x01\x01\x00\xc9\xfe\x92\xef\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    (assets_dir / "red_pixel.png").write_bytes(png_1x1)

    app = pf.App(title="H4.5 Asset Serve E2E", assets_dir=assets_dir)

    @app.page("/")
    def index() -> pf.VNode:
        loaded_msg = pf.state("loading")
        tex = Texture.from_file("red_pixel.png", id="h45-file-tex")
        cube = Mesh(
            BoxGeometry(1.0, 1.0, 1.0),
            StandardMaterial(color="#ffffff", map=tex, id="h45-tex-mat"),
            position=(-1.0, 0.0, 0.0),
        )
        mdl = load_gltf(
            "/assets/served_model.glb",
            position=(1.0, 0.0, 0.0),
            id="h45-served-glb",
            on_load=lambda info: loaded_msg.set(f"loaded:{info.get('mesh_count', 0)}"),
        )
        view = View3D(scene=Scene(AmbientLight(), DirectionalLight(), cube, mdl), test_id="v45")
        return pf.Page(
            pf.Column(pf.Text(lambda: loaded_msg.value, test_id="h45-status"), view.to_vnode())
        )

    with _serve_app(app) as base_url, pw.sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        page = b.new_page()
        console_errors: list[str] = []
        page.on("pageerror", lambda e: console_errors.append(str(e)))
        page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)

        page.goto(base_url, wait_until="domcontentloaded")
        page.wait_for_function(
            "() => document.querySelector('[data-testid=\"h45-status\"]')"
            "?.textContent === 'loaded:1'",
            timeout=45000,
        )
        vid = page.evaluate("() => Object.keys(window.__PYFRONT_3D__)[0]")
        has_tex = page.evaluate(
            "(v) => window.__PYFRONT_3D_INSPECT__[v].hasTexture('h45-file-tex')", vid
        )
        assert has_tex
        assert console_errors == []
        b.close()
