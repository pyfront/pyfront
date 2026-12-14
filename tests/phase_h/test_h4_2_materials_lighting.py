"""Phase H4.2 Tests: 3D Materials, Procedural Textures, Lighting, Shadows, Fog & E2E."""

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
    BasicMaterial,
    BoxGeometry,
    DataTexture,
    DirectionalLight,
    Fog,
    FogExp2,
    HemisphereLight,
    LineBasicMaterial,
    Mesh,
    NormalMaterial,
    PerspectiveCamera,
    PhongMaterial,
    PointsMaterial,
    RendererConfig,
    Scene,
    ShadowConfig,
    SpotLight,
    StandardMaterial,
    Texture,
    View3D,
    make_checker_texture,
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


def test_h4_2_material_validation_cloning_and_shared_refcounting() -> None:
    # Range & option validation
    with pytest.raises(ValueError, match="roughness"):
        StandardMaterial(roughness=1.2)
    with pytest.raises(ValueError, match="metalness"):
        StandardMaterial(metalness=-0.1)
    with pytest.raises(ValueError, match="opacity"):
        BasicMaterial(opacity=1.5)
    with pytest.raises(ValueError, match="alpha_test"):
        StandardMaterial(alpha_test=-0.01)
    with pytest.raises(ValueError, match="emissive_intensity"):
        StandardMaterial(emissive_intensity=-1.0)
    with pytest.raises(ValueError, match="shininess"):
        PhongMaterial(shininess=-2.0)
    with pytest.raises(ValueError, match="side"):
        StandardMaterial(side="invalid")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="finite"):
        StandardMaterial(roughness=math.nan)

    line_mat = LineBasicMaterial(color="#38bdf8", linewidth=2.0)
    assert line_mat.linewidth == 2.0
    pts_mat = PointsMaterial(color="#fde047", size=0.12)
    assert pts_mat.size == 0.12
    norm_mat = NormalMaterial(flat_shading=True)
    assert norm_mat.to_spec()["flat_shading"] is True

    tex = make_checker_texture(size=8, id="u-checker")
    mat = StandardMaterial(
        color="#7c5cfc",
        roughness=0.4,
        metalness=0.6,
        emissive="#ff8800",
        emissive_intensity=0.5,
        map=tex,
        id="u-shared-std",
    )
    assert tex.ref_count == 1

    geom = BoxGeometry(1.0, 1.0, 1.0)
    mesh_a = Mesh(geom, mat)
    mesh_b = Mesh(geom, mat)
    assert mat.ref_count == 2
    assert mesh_a.cast_shadow is False
    assert mesh_a.receive_shadow is False

    # Cloning preserves independent mutable props while sharing underlying Texture
    clone = mat.clone()
    assert clone.id != mat.id
    assert clone.roughness == 0.4
    assert tex.ref_count == 2
    clone.color = "#22c55e"
    assert mat.color == "#7c5cfc"

    mesh_a.dispose()
    assert not mat.disposed
    assert mat.ref_count == 1
    mesh_b.dispose()
    assert mat.disposed
    assert mat.ref_count == 0
    # Clone still holds one ref on tex until clone is disposed
    assert not tex.disposed
    assert tex.ref_count == 1
    clone.dispose()
    assert tex.disposed
    assert tex.ref_count == 0


def test_h4_2_textures_lights_shadows_and_environment_validation() -> None:
    # H4.5 enabled Texture.from_file while still blocking traversal & unsafe schemes
    local_tex = Texture.from_file("brick.png")
    assert local_tex.source == "/assets/brick.png"
    with pytest.raises(ValueError, match="traversal"):
        Texture.from_file("../secret.png")
    with pytest.raises(ValueError, match="disallowed"):
        Texture("https://example.com/brick.png")
    with pytest.raises(ValueError, match="RGBA buffer"):
        DataTexture(b"\x00\x00", width=4, height=4)

    lin_tex = DataTexture(b"\xff" * 16, width=2, height=2, color_space="srgb")
    with pytest.raises(ValueError, match="linear"):
        StandardMaterial(normal_map=lin_tex)

    # Lights & ShadowConfig validation
    with pytest.raises(ValueError, match="quality"):
        ShadowConfig(quality="ultra")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="map_size"):
        ShadowConfig(map_size=(16, 16))
    with pytest.raises(ValueError, match="angle"):
        SpotLight(angle=0.0)
    with pytest.raises(ValueError, match="penumbra"):
        SpotLight(penumbra=1.5)

    amb = AmbientLight(intensity=0.5)
    assert amb.cast_shadow is False
    with pytest.raises(ValueError, match="does not support"):
        amb.cast_shadow = True

    hemi = HemisphereLight(sky_color="#bae6fd", ground_color="#334155", intensity=0.6)
    assert hemi.to_spec()["ground_color"] == "#334155"

    # Fog & RendererConfig validation
    with pytest.raises(ValueError, match="near < far"):
        Fog(near=10.0, far=5.0)
    with pytest.raises(ValueError, match="density"):
        FogExp2(density=-0.1)
    with pytest.raises(ValueError, match="tone_mapping"):
        RendererConfig(tone_mapping="invalid")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="positive"):
        RendererConfig(tone_mapping_exposure=0.0)


def test_h4_2_incremental_ops_and_no_redundant_emit() -> None:
    mat = StandardMaterial(color="#7c5cfc", roughness=0.5, metalness=0.2, id="inc-mat")
    dir_light = DirectionalLight(
        color="#ffffff",
        intensity=1.5,
        position=(3.0, 5.0, 4.0),
        shadow=ShadowConfig(enabled=False, quality="low"),
        id="inc-dir",
    )
    mesh = Mesh(BoxGeometry(), mat, cast_shadow=True, receive_shadow=True, id="inc-mesh")
    fog = Fog(color="#111827", near=4.0, far=20.0)
    scene = Scene(dir_light, mesh, fog=fog, background="#0f172a")
    view = View3D(scene=scene, camera=PerspectiveCamera())

    scope = pf.Scope()
    ops: list[dict[str, Any]] = []
    view._bind_reactive_to_scope("v3d_test", scope, ops.extend)
    ops.clear()

    # Redundant assignments emit 0 ops
    mat.roughness = 0.5
    dir_light.intensity = 1.5
    assert ops == []

    # Incremental mutations emit targeted ops
    mat.roughness = 0.25
    dir_light.intensity = 2.5
    dir_light.target = (1.0, 0.5, -1.0)
    dir_light.shadow.quality = "high"
    dir_light.shadow.enabled = True
    fog.near = 6.0
    view.tone_mapping = "reinhard"
    view.tone_mapping_exposure = 1.4

    op_names = [o["op"] for o in ops]
    assert op_names == [
        "update_material",
        "update_light",
        "update_light",
        "update_light",
        "update_light",
        "update_scene",
        "update_renderer",
        "update_renderer",
    ]
    assert ops[0]["props"] == {"roughness": 0.25}
    assert ops[3]["shadow"]["map_size"] == [2048, 2048]
    assert ops[4]["shadow"]["enabled"] is True
    assert ops[5]["fog"]["near"] == 6.0
    assert ops[6]["tone_mapping"] == "reinhard"
    assert ops[7]["tone_mapping_exposure"] == 1.4
    scope.dispose()


@pytest.mark.browser
def test_h4_2_material_lab_browser_e2e(tmp_path: Path) -> None:
    pw = pytest.importorskip("playwright.sync_api")
    assert cli_main(["check", "examples/3d-material-lab/app.py"]) == 0

    with (
        _serve_example("examples/3d-material-lab/app.py", "h4_2_ml_app", tmp_path) as base_url,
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
        init = page.evaluate(
            """(vid) => {
                const ins = window.__PYFRONT_3D_INSPECT__[vid];
                const canvas = document.querySelector("[data-testid='ml-view3d'] canvas");
                const gl = canvas.getContext("webgl2") || canvas.getContext("webgl");
                const px = new Uint8Array(gl.drawingBufferWidth * gl.drawingBufferHeight * 4);
                gl.readPixels(0, 0, gl.drawingBufferWidth, gl.drawingBufferHeight,
                              gl.RGBA, gl.UNSIGNED_BYTE, px);
                let nonBg = 0;
                for (let i = 0; i < px.length; i += 16) {
                    if (px[i] > 20 || px[i + 1] > 25 || px[i + 2] > 45) nonBg++;
                }
                return {
                    sharedRefCount: ins.getMaterialRefCount('ml-shared-mat'),
                    checkerRefCount: ins.getTextureRefCount('ml-checker-tex'),
                    hasCheckerTex: ins.hasTexture('ml-checker-tex'),
                    sharedState: ins.getMaterialState('ml-shared-mat'),
                    texState: ins.getMaterialState('ml-textured-mat'),
                    nonBgSamples: nonBg,
                };
            }""",
            vid,
        )
        assert init["sharedRefCount"] == 2
        assert init["checkerRefCount"] == 1
        assert init["hasCheckerTex"] is True
        assert init["sharedState"]["type"] == "MeshStandardMaterial"
        assert init["texState"]["textures"].get("map") == "ml-checker-tex"
        assert init["nonBgSamples"] > 100

        # Toggle wireframe, transparent, double-sided -> incremental updates preserve identity
        page.get_by_test_id("btn-toggle-wireframe").click()
        page.wait_for_function(
            "() => document.querySelector('[data-testid=\"ml-status\"]')"
            "?.textContent.includes('Wireframe=ON')",
            timeout=5000,
        )
        page.get_by_test_id("btn-toggle-transparent").click()
        page.wait_for_function(
            "() => document.querySelector('[data-testid=\"ml-status\"]')"
            "?.textContent.includes('Transparent=ON')",
            timeout=5000,
        )
        page.get_by_test_id("btn-toggle-double-sided").click()
        page.wait_for_function(
            "() => document.querySelector('[data-testid=\"ml-status\"]')"
            "?.textContent.includes('Double-sided=ON')",
            timeout=5000,
        )

        # Update roughness & metalness range inputs
        page.get_by_test_id("ml-roughness").fill("0.85")
        page.get_by_test_id("ml-roughness").dispatch_event("input")
        page.wait_for_function(
            "() => document.querySelector('[data-testid=\"ml-status\"]')"
            "?.textContent.includes('0.85')",
            timeout=5000,
        )
        page.get_by_test_id("ml-metalness").fill("0.9")
        page.get_by_test_id("ml-metalness").dispatch_event("input")
        page.wait_for_function(
            "() => document.querySelector('[data-testid=\"ml-status\"]')"
            "?.textContent.includes('0.90')",
            timeout=5000,
        )

        mat_after = page.evaluate(
            "(vid) => window.__PYFRONT_3D_INSPECT__[vid].getMaterialState('ml-shared-mat')",
            vid,
        )
        assert mat_after["wireframe"] is True
        assert mat_after["transparent"] is True
        assert mat_after["side"] == 2
        assert abs(mat_after["roughness"] - 0.85) < 1e-4
        assert abs(mat_after["metalness"] - 0.90) < 1e-4

        # Clone shared material onto twin mesh -> twin gets independent green material
        page.get_by_test_id("btn-clone-shared").click()
        page.wait_for_function(
            "() => document.querySelector('[data-testid=\"ml-status\"]')"
            "?.textContent.includes('Cloned shared_mat')",
            timeout=5000,
        )
        clone_res = page.evaluate(
            """(vid) => {
                const ins = window.__PYFRONT_3D_INSPECT__[vid];
                const twinSt = ins.getObjectState('ml-twin-mesh');
                return {
                    sharedRefCount: ins.getMaterialRefCount('ml-shared-mat'),
                    twinMatId: twinSt.materialId,
                    twinMatState: ins.getMaterialState(twinSt.materialId),
                };
            }""",
            vid,
        )
        assert clone_res["sharedRefCount"] == 1
        assert clone_res["twinMatId"] != "ml-shared-mat"
        assert clone_res["twinMatState"]["color"].lower() == "#22c55e"

        # Switch Basic -> Phong -> Normal on primary mesh
        for btn_id, expected_type in (
            ("btn-mode-basic", "MeshBasicMaterial"),
            ("btn-mode-phong", "MeshPhongMaterial"),
            ("btn-mode-normal", "MeshNormalMaterial"),
        ):
            page.get_by_test_id(btn_id).click()
            page.wait_for_function(
                f"() => window.__PYFRONT_3D_INSPECT__['{vid}']"
                f".getMaterialState(window.__PYFRONT_3D_INSPECT__['{vid}']"
                f".getObjectState('ml-primary-mesh').materialId)?.type === '{expected_type}'",
                timeout=5000,
            )

        # Toggle Checkerboard texture off and verify removal
        page.get_by_test_id("btn-toggle-texture").click()
        page.wait_for_function(
            f"() => !window.__PYFRONT_3D_INSPECT__['{vid}']"
            ".getMaterialState('ml-textured-mat').textures.map",
            timeout=5000,
        )

        assert console_errors == []
        assert backend_reqs == []
        b.close()


@pytest.mark.browser
def test_h4_2_lighting_shadows_fog_browser_e2e(tmp_path: Path) -> None:
    pw = pytest.importorskip("playwright.sync_api")
    assert cli_main(["check", "examples/3d-lighting-studio/app.py"]) == 0

    with (
        _serve_example("examples/3d-lighting-studio/app.py", "h4_2_ls_app", tmp_path) as base_url,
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

        def _canvas_checksum() -> int:
            return int(
                page.evaluate(
                    """() => {
                        const c = document.querySelector("[data-testid='ls-view3d'] canvas");
                        const gl = c.getContext("webgl2") || c.getContext("webgl");
                        const px = new Uint8Array(
                            gl.drawingBufferWidth * gl.drawingBufferHeight * 4
                        );
                        gl.readPixels(0, 0, gl.drawingBufferWidth, gl.drawingBufferHeight,
                                      gl.RGBA, gl.UNSIGNED_BYTE, px);
                        let sum = 0;
                        for (let i = 0; i < px.length; i += 4) {
                            sum = (sum + px[i] * 3 + px[i + 1] * 5 + px[i + 2] * 7) % 1000000007;
                        }
                        return sum;
                    }"""
                )
            )

        init = page.evaluate(
            """(vid) => {
                const ins = window.__PYFRONT_3D_INSPECT__[vid];
                window.__refDirLight = ins.getObjectRef('ls-dir');
                return {
                    dir: ins.getLightState('ls-dir'),
                    hemi: ins.getLightState('ls-hemi'),
                    sphere: ins.getObjectState('ls-hero-sphere'),
                    ground: ins.getObjectState('ls-ground'),
                    env: ins.getSceneEnvState(),
                };
            }""",
            vid,
        )
        assert init["dir"]["castShadow"] is True
        assert init["dir"]["shadowMapSize"] == [1024, 1024]
        assert init["hemi"]["groundColor"] == "#334155"
        assert init["sphere"]["castShadow"] is True
        assert init["ground"]["receiveShadow"] is True
        assert init["env"]["toneMapping"] == "aces"

        sum_shadows_on = _canvas_checksum()

        # Disable shadows -> verify Three.js castShadow updates AND actual rendered pixels change
        page.get_by_test_id("btn-toggle-shadows").click()
        page.wait_for_function(
            f"() => window.__PYFRONT_3D_INSPECT__['{vid}'].getLightState('ls-dir')"
            ".castShadow === false",
            timeout=5000,
        )
        sum_shadows_off = _canvas_checksum()
        assert sum_shadows_off != sum_shadows_on

        # Switch shadow preset to High (2048x2048) & move directional light keeping same JS ref
        page.get_by_test_id("btn-shadow-high").click()
        page.get_by_test_id("btn-move-dir-light").click()
        page.wait_for_function(
            f"() => window.__PYFRONT_3D_INSPECT__['{vid}'].getLightState('ls-dir')"
            ".shadowMapSize[0] === 2048",
            timeout=5000,
        )
        same_dir_ref = page.evaluate(
            f"() => window.__PYFRONT_3D_INSPECT__['{vid}'].getObjectRef('ls-dir') "
            "=== window.__refDirLight"
        )
        assert same_dir_ref is True

        # Toggle PointLight & SpotLight on
        page.get_by_test_id("btn-toggle-point").click()
        page.get_by_test_id("btn-toggle-spot").click()
        page.wait_for_function(
            f"() => window.__PYFRONT_3D_INSPECT__['{vid}'].getLightState('ls-point').visible "
            f"&& window.__PYFRONT_3D_INSPECT__['{vid}'].getLightState('ls-spot').visible",
            timeout=5000,
        )

        # Verify Linear & Exp2 Fog + pixel difference vs Fog None
        sum_no_fog = _canvas_checksum()
        page.get_by_test_id("btn-fog-exp2").click()
        page.wait_for_function(
            f"() => window.__PYFRONT_3D_INSPECT__['{vid}'].getSceneEnvState()"
            ".fogKind === 'exp2'",
            timeout=5000,
        )
        sum_exp2_fog = _canvas_checksum()
        assert sum_exp2_fog != sum_no_fog

        # Verify ToneMapping & Background change
        page.get_by_test_id("btn-tm-reinhard").click()
        page.get_by_test_id("btn-bg-toggle").click()
        page.wait_for_function(
            f"() => window.__PYFRONT_3D_INSPECT__['{vid}'].getSceneEnvState()"
            ".toneMapping === 'reinhard'",
            timeout=5000,
        )

        assert console_errors == []
        assert backend_reqs == []
        b.close()
