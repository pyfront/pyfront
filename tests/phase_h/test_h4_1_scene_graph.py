"""Phase H4.1 Tests: 3D Math, Scene Graph, Binary BufferGeometry & Chromium E2E."""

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
from pyfront.browser_runtime.assets import resolve_pyodide_dir, resolve_three_dir
from pyfront.cli.main import main as cli_main
from pyfront.graphics3d import (
    AmbientLight,
    AxesHelper,
    BoxGeometry,
    BufferGeometry,
    CapsuleGeometry,
    ConeGeometry,
    CylinderGeometry,
    DirectionalLight,
    Euler,
    GridHelper,
    Group,
    Line,
    Matrix4,
    Mesh,
    PerspectiveCamera,
    PlaneGeometry,
    Points,
    Quaternion,
    Scene,
    SphereGeometry,
    StandardMaterial,
    TorusGeometry,
    Vector3,
    View3D,
)


@contextmanager
def _serve_example(rel_path: str, mod_name: str, tmp_path: Path) -> Iterator[str]:
    src = Path(__file__).resolve().parents[2] / rel_path
    app_copy = tmp_path / f"{mod_name}.py"
    app_copy.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
    spec = importlib.util.spec_from_file_location(mod_name, app_copy)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        port = int(s.getsockname()[1])
    srv = uvicorn.Server(
        uvicorn.Config(mod.app.asgi_app, host="127.0.0.1", port=port, log_level="warning")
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
        sys.modules.pop(mod_name, None)


def test_3d_math_vector_euler_quaternion_matrix4() -> None:
    v1 = Vector3(3.0, 4.0, 0.0)
    v2 = Vector3(1.0, 0.0, 0.0)
    assert abs(v1.length() - 5.0) < 1e-9
    assert v1.normalize().approx_eq((0.6, 0.8, 0.0))
    assert abs(v1.dot(v2) - 3.0) < 1e-9
    assert Vector3(1, 0, 0).cross((0, 1, 0)).approx_eq((0, 0, 1))
    assert abs(Vector3(0, 0, 0).distance_to((0, 3, 4)) - 5.0) < 1e-9
    assert Vector3(0, 0, 0).lerp((10, 20, 30), 0.25).approx_eq((2.5, 5.0, 7.5))
    with pytest.raises(ZeroDivisionError):
        _ = v1 / 0.0

    # Euler degrees <-> radians <-> Quaternion
    e_deg = Euler.from_degrees(0.0, 90.0, 0.0)
    assert abs(e_deg.y - math.pi / 2.0) < 1e-9
    q_y90 = e_deg.to_quaternion()
    rotated = q_y90.transform_vector((1.0, 0.0, 0.0))
    assert rotated.approx_eq((0.0, 0.0, -1.0), tol=1e-6)
    assert (q_y90 @ q_y90.inverse()).transform_vector((2, 3, 4)).approx_eq((2, 3, 4), tol=1e-6)

    q_half = Quaternion.identity().slerp(Quaternion.from_axis_angle((0, 1, 0), math.pi / 2), 0.5)
    assert abs(math.degrees(q_half.to_euler().y) - 45.0) < 1e-5

    # Matrix4 compose, decompose, multiply, inverse, point vs direction
    m = Matrix4.compose(Vector3(10, 20, 30), q_y90, Vector3(2, 3, 4))
    dp, dq, ds = m.decompose()
    assert dp.approx_eq((10, 20, 30), tol=1e-6)
    assert ds.approx_eq((2, 3, 4), tol=1e-6)
    assert dq.transform_vector((1, 0, 0)).approx_eq((0, 0, -1), tol=1e-6)

    pt = m.transform_point((1, 0, 0))
    assert pt.approx_eq((10, 20, 28), tol=1e-6)
    direction = m.transform_direction((1, 0, 0))
    assert direction.approx_eq((0, 0, -2), tol=1e-6)
    assert m.inverse().transform_point(pt).approx_eq((1, 0, 0), tol=1e-6)
    with pytest.raises(ZeroDivisionError):
        Matrix4.scaling(1, 0, 1).inverse()


def test_scene_hierarchy_reparenting_world_transforms_and_cycles() -> None:
    scene = Scene()
    rig = Group(position=(10.0, 0.0, 0.0), scale=(2.0, 2.0, 2.0), name="rig")
    arm = Group(position=(1.0, 0.0, 0.0), rotation=(0.0, math.pi / 2.0, 0.0), name="arm")
    leaf = Mesh(BoxGeometry(), StandardMaterial(), position=(2.0, 0.0, 0.0), name="leaf")

    rig.add(arm)
    arm.add(leaf)
    scene.add(rig)

    assert leaf.parent is arm
    assert arm.parent is rig
    assert leaf._scene_owner is scene
    # rig pos=(10,0,0) + scale=2 * (arm pos=(1,0,0) + rotY(+90deg) * (2,0,0) -> (0,0,-2))
    # => world = (12, 0, -4)
    assert leaf.world_position().approx_eq((12.0, 0.0, -4.0), tol=1e-5)
    assert leaf.world_scale().approx_eq((2.0, 2.0, 2.0), tol=1e-5)
    assert leaf.world_to_local((12.0, 0.0, -4.0)).approx_eq((0.0, 0.0, 0.0), tol=1e-5)

    # Circular hierarchy rejected
    with pytest.raises(ValueError, match="Circular"):
        arm.add(rig)
    with pytest.raises(ValueError, match="Circular"):
        arm.add(arm)

    # Reparenting removes from previous parent cleanly without duplication
    other_group = Group(position=(0.0, 5.0, 0.0), name="other")
    scene.add(other_group)
    other_group.add(leaf)
    assert leaf not in arm.children
    assert leaf.parent is other_group
    assert leaf.world_position().approx_eq((2.0, 5.0, 0.0), tol=1e-5)

    assert scene.find_by_id(leaf.id) is leaf
    assert scene.find_by_name("rig") == [rig]


def test_geometry_validation_binary_buffer_shared_refs_and_disposal() -> None:
    # Parameter validation across new primitives
    with pytest.raises(ValueError):
        SphereGeometry(radius=-1)
    with pytest.raises(ValueError):
        PlaneGeometry(width=0)
    with pytest.raises(ValueError):
        CylinderGeometry(radius_top=0, radius_bottom=0)
    with pytest.raises(ValueError):
        ConeGeometry(radial_segments=2)
    with pytest.raises(ValueError):
        TorusGeometry(tube=0)
    with pytest.raises(ValueError):
        CapsuleGeometry(length=-0.5)

    # Custom BufferGeometry packs binary buffer directly (no JSON float arrays)
    bg = BufferGeometry(
        positions=[(0, 0, 0), (1, 0, 0), (0, 2, 0)],
        uvs=[(0, 0), (1, 0), (0, 1)],
        indices=[0, 1, 2],
        id="bg_custom",
    )
    box3 = bg.compute_bounding_box()
    sph = bg.compute_bounding_sphere()
    assert box3.min.approx_eq((0, 0, 0))
    assert box3.max.approx_eq((1, 2, 0))
    assert sph.radius > 1.0
    spec = bg.to_spec()
    assert "positions" not in spec  # must never serialize vertex floats into JSON spec
    header, blob = bg.pack_binary()
    assert header["attributes"]["position"]["byte_length"] == 36  # 9 floats * 4 bytes
    assert header["index"]["byte_length"] == 12  # 3 uint32s * 4 bytes
    assert len(blob) == header["attributes"]["position"]["byte_length"] + 24 + 12

    # Shared geometry & shared material ref-counting and safe disposal
    shared_g = BoxGeometry(1, 1, 1, id="sg_ref")
    shared_m = StandardMaterial(color="#8B5CF6", id="sm_ref")
    m1 = Mesh(shared_g, shared_m, id="m1")
    m2 = Mesh(shared_g, shared_m, id="m2")
    scene = Scene(
        AmbientLight(),
        DirectionalLight(),
        m1,
        m2,
        Line(BufferGeometry(positions=(0, 0, 0, 1, 1, 1))),
        Points(BufferGeometry(positions=(0, 1, 0))),
        AxesHelper(1.5),
        GridHelper(8.0, 8),
    )

    emitted: list[dict[str, Any]] = []
    view = View3D(scene=scene, camera=PerspectiveCamera())
    scope = pf.Scope()
    view._bind_reactive_to_scope("v3d_test", scope, emitted.extend)

    assert shared_g.ref_count == 2
    assert shared_m.ref_count == 2

    # Disposing m1 MUST NOT dispose shared_g or shared_m while m2 is still alive
    m1.dispose()
    m1.dispose()  # double disposal is idempotent
    assert m1.disposed
    assert shared_g.ref_count == 1
    assert not shared_g.disposed
    assert not shared_m.disposed

    # Reparenting + redundant transform no-op check
    emitted.clear()
    m2.position = m2.position
    assert emitted == []  # redundant setter emits zero patches
    m2.rotation_degrees = (0.0, 90.0, 0.0)
    assert any(op["op"] == "update_object" and op["object_id"] == "m2" for op in emitted)

    # Disposing m2 drops ref_count to 0 -> resources disposed cleanly
    m2.dispose()
    assert shared_g.ref_count == 0 and shared_g.disposed
    assert shared_m.ref_count == 0 and shared_m.disposed

    scene.dispose()
    assert scene.disposed
    scope.dispose()


@pytest.mark.browser
def test_h4_1_scene_graph_example_e2e(tmp_path: Path) -> None:
    if resolve_pyodide_dir() is None or resolve_three_dir() is None:
        pytest.skip("Pyodide or Three.js 0.187.0 runtime assets missing.")
    pw = pytest.importorskip("playwright.sync_api")

    # Verify CLI check passes cleanly on the new example
    assert cli_main(["check", "examples/3d-scene-graph/app.py"]) == 0

    with (
        _serve_example("examples/3d-scene-graph/app.py", "h4_1_sg_app", tmp_path) as base_url,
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
        ready_flag = True

        vid = page.evaluate("() => Object.keys(window.__PYFRONT_3D__)[0]")
        # Verify object creation & capture live JS object references for identity checks
        init_check = page.evaluate(
            """(vid) => {
                const ins = window.__PYFRONT_3D_INSPECT__[vid];
                window.__refCube = ins.getObjectRef('sg-child-cube');
                window.__refSat = ins.getObjectRef('sg-satellite');
                const customSt = ins.getObjectState('sg-custom-mesh');
                const canvas = document.querySelector("[data-testid='sg-view3d'] canvas");
                const gl = canvas.getContext("webgl2") || canvas.getContext("webgl");
                const px = new Uint8Array(4);
                const cx = Math.floor(gl.drawingBufferWidth / 2);
                const cy = Math.floor(gl.drawingBufferHeight / 2);
                gl.readPixels(cx, cy, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px);
                return {
                    hasRig: Boolean(ins.getObjectRef('sg-rig')),
                    hasLine: Boolean(ins.getObjectRef('sg-line')),
                    hasPoints: Boolean(ins.getObjectRef('sg-points')),
                    hasAxes: Boolean(ins.getObjectRef('sg-axes')),
                    hasGrid: Boolean(ins.getObjectRef('sg-grid')),
                    sharedRefs: ins.getGeometryRefCount('shared-box-geom'),
                    customGeomOk: ins.hasGeometry('sg-custom-tri'),
                    satParent: ins.getObjectState('sg-satellite').parentPfId,
                    customState: customSt,
                    centerPx: Array.from(px),
                };
            }""",
            vid,
        )
        assert init_check["hasRig"]
        assert init_check["hasLine"]
        assert init_check["hasPoints"]
        assert init_check["hasAxes"]
        assert init_check["hasGrid"]
        assert init_check["sharedRefs"] == 2
        assert init_check["customGeomOk"]
        assert init_check["satParent"] == "sg-arm"
        assert init_check["centerPx"][:3] != [11, 17, 32]

        # 1. Transform Rig, Arm, Scale, Child -> verify Three.js worldPosition & stable identity
        page.get_by_test_id("btn-move-rig").click()
        page.wait_for_function(
            "() => document.querySelector('[data-testid=\"sg-status\"]')"
            "?.textContent.includes('Moved RigGroup')",
            timeout=5000,
        )
        page.get_by_test_id("btn-rot-arm").click()
        page.wait_for_function(
            "() => document.querySelector('[data-testid=\"sg-status\"]')"
            "?.textContent.includes('Rotated ArmGroup')",
            timeout=5000,
        )
        page.get_by_test_id("btn-scale-rig").click()
        page.wait_for_function(
            "() => document.querySelector('[data-testid=\"sg-status\"]')"
            "?.textContent.includes('Scaled RigGroup to 1.25x')",
            timeout=5000,
        )
        page.get_by_test_id("btn-move-child").click()
        page.wait_for_function(
            "() => document.querySelector('[data-testid=\"sg-status\"]')"
            "?.textContent.includes('Moved child cube')",
            timeout=5000,
        )

        # Compare Python world position printout vs Three.js live matrixWorld
        status_txt = page.get_by_test_id("sg-status").inner_text()
        xform_res = page.evaluate(
            """(vid) => {
                const ins = window.__PYFRONT_3D_INSPECT__[vid];
                return {
                    sameCubeRef: ins.getObjectRef('sg-child-cube') === window.__refCube,
                    cubeWorld: ins.getObjectState('sg-child-cube').worldPosition,
                };
            }""",
            vid,
        )
        assert xform_res["sameCubeRef"]
        wx, wy, wz = xform_res["cubeWorld"]
        expected_str = f"ChildWorld=({wx:.2f}, {wy:.2f}, {wz:.2f})"
        assert expected_str in status_txt, f"Expected {expected_str} in {status_txt}"

        # 2. Reparent Satellite to Scene root & verify same Three.js object reference preserved
        page.get_by_test_id("btn-reparent").click()
        page.wait_for_function(
            "() => document.querySelector('[data-testid=\"sg-status\"]')"
            "?.textContent.includes('Reparented satellite -> Scene root')",
            timeout=5000,
        )
        reparent_res = page.evaluate(
            """(vid) => {
                const ins = window.__PYFRONT_3D_INSPECT__[vid];
                return {
                    sameSatRef: ins.getObjectRef('sg-satellite') === window.__refSat,
                    parentId: ins.getObjectState('sg-satellite').parentPfId,
                };
            }""",
            vid,
        )
        assert reparent_res["sameSatRef"]
        assert reparent_res["parentId"] is None

        # 3. Toggle visibility
        page.get_by_test_id("btn-vis").click()
        page.wait_for_function(
            "(vid) => window.__PYFRONT_3D_INSPECT__[vid]"
            ".getObjectState('sg-arm').visible === false",
            arg=vid,
            timeout=5000,
        )
        page.get_by_test_id("btn-vis").click()
        page.wait_for_function(
            "(vid) => window.__PYFRONT_3D_INSPECT__[vid]"
            ".getObjectState('sg-arm').visible === true",
            arg=vid,
            timeout=5000,
        )

        # 4. Insert/remove using shared_box -> swap twin -> shared_box stays valid!
        page.get_by_test_id("btn-add").click()
        page.wait_for_function(
            "(vid) => window.__PYFRONT_3D_INSPECT__[vid]"
            ".getGeometryRefCount('shared-box-geom') === 3",
            arg=vid,
            timeout=5000,
        )
        page.get_by_test_id("btn-rem").click()
        page.wait_for_function(
            "(vid) => window.__PYFRONT_3D_INSPECT__[vid]"
            ".getGeometryRefCount('shared-box-geom') === 2",
            arg=vid,
            timeout=5000,
        )
        page.get_by_test_id("btn-swap-geom").click()
        page.wait_for_function(
            "(vid) => window.__PYFRONT_3D_INSPECT__[vid]"
            ".getGeometryRefCount('shared-box-geom') === 1",
            arg=vid,
            timeout=5000,
        )
        assert page.evaluate(
            "(vid) => window.__PYFRONT_3D_INSPECT__[vid].hasGeometry('shared-box-geom')", vid
        )

        # 5. Dynamic custom BufferGeometry binary morph
        page.get_by_test_id("btn-morph").click()
        page.wait_for_function(
            "() => document.querySelector('[data-testid=\"sg-status\"]')"
            "?.textContent.includes('binary transfer')",
            timeout=5000,
        )

        assert backend_reqs == []
        assert console_errors == []
        b.close()
