"""Phase H4.2 Reference App: PyFront 3D Material & Procedural Texture Lab.

Demonstrates Standard (PBR), Basic (Unlit), Phong (Specular), and Normal materials,
incremental property updates, shared material ref-counting, intentional cloning,
wireframe/opacity/double-sided modes, and binary DataTexture RGBA checkerboard maps.
"""

from __future__ import annotations

import pyfront as pf
from pyfront.graphics3d import (
    AmbientLight,
    BasicMaterial,
    BoxGeometry,
    DirectionalLight,
    GridHelper,
    Mesh,
    NormalMaterial,
    PerspectiveCamera,
    PhongMaterial,
    PlaneGeometry,
    Scene,
    SphereGeometry,
    StandardMaterial,
    View3D,
    make_checker_texture,
)

app = pf.App(title="PyFront H4.2 3D Material Lab", debug=True)


@app.page("/")
def home() -> pf.VNode:
    color_hex = pf.state("#8b5cf6")
    roughness_val = pf.state(0.35)
    metalness_val = pf.state(0.2)
    emissive_int = pf.state(0.0)
    opacity_val = pf.state(1.0)
    transparent_on = pf.state(False)
    wireframe_on = pf.state(False)
    double_sided_on = pf.state(False)
    mode_label = pf.state("standard")
    cloned_done = pf.state(False)
    texture_on = pf.state(True)
    status = pf.state("Ready — inspect PBR, Basic, Phong, Normal materials & DataTexture")

    # Shared PBR material across primary sphere & twin cube
    shared_mat = StandardMaterial(
        color="#8b5cf6",
        roughness=0.35,
        metalness=0.2,
        emissive="#f59e0b",
        emissive_intensity=0.0,
        id="ml-shared-mat",
    )
    basic_mat = BasicMaterial(color="#38bdf8", id="ml-basic-mat")
    phong_mat = PhongMaterial(
        color="#ec4899", specular="#ffffff", shininess=80.0, id="ml-phong-mat"
    )
    normal_mat = NormalMaterial(id="ml-normal-mat")

    checker_tex = make_checker_texture(
        size=8,
        color_a=(245, 158, 11, 255),
        color_b=(30, 41, 59, 255),
        repeat=(4.0, 4.0),
        id="ml-checker-tex",
    )
    textured_mat = StandardMaterial(
        color="#ffffff",
        roughness=0.45,
        metalness=0.1,
        map=checker_tex,
        id="ml-textured-mat",
    )

    primary_mesh = Mesh(
        SphereGeometry(radius=0.85, width_segments=32, height_segments=24),
        shared_mat,
        position=(-1.35, 0.95, 0.0),
        id="ml-primary-mesh",
    )
    twin_mesh = Mesh(
        BoxGeometry(1.15, 1.15, 1.15),
        shared_mat,
        position=(0.25, 0.75, 0.0),
        id="ml-twin-mesh",
    )
    textured_mesh = Mesh(
        BoxGeometry(1.15, 1.15, 1.15),
        textured_mat,
        position=(1.9, 0.75, 0.0),
        id="ml-textured-mesh",
    )
    ground = Mesh(
        PlaneGeometry(width=10.0, height=10.0),
        StandardMaterial(color="#1e293b", roughness=0.9, metalness=0.05, id="ml-ground-mat"),
        rotation=(-1.57079632679, 0.0, 0.0),
        id="ml-ground",
    )

    scene = Scene(
        AmbientLight(intensity=0.65, id="ml-ambient"),
        DirectionalLight(intensity=1.6, position=(4.0, 7.0, 5.0), id="ml-key"),
        GridHelper(size=10.0, divisions=10, id="ml-grid"),
        ground,
        primary_mesh,
        twin_mesh,
        textured_mesh,
        background="#0b1120",
    )
    cam = PerspectiveCamera(fov=45, position=(0.3, 2.7, 5.6), target=(0.25, 0.75, 0.0))
    view = View3D(scene=scene, camera=cam, width=720, height=400, test_id="ml-view3d")

    def _active_mat():
        m = mode_label.peek()
        if m == "basic":
            return basic_mat
        if m == "phong":
            return phong_mat
        if m == "normal":
            return normal_mat
        return shared_mat

    def _on_color_input(ev) -> None:
        val = str(getattr(ev, "value", "#8b5cf6") or "#8b5cf6")
        color_hex.set(val)
        _active_mat().color = val
        status.set(f"Color updated to {val}")

    def _on_roughness_input(ev) -> None:
        val = max(0.0, min(1.0, float(getattr(ev, "value", 0.35))))
        roughness_val.set(val)
        shared_mat.roughness = val
        status.set(f"Roughness updated to {val:.2f}")

    def _on_metalness_input(ev) -> None:
        val = max(0.0, min(1.0, float(getattr(ev, "value", 0.2))))
        metalness_val.set(val)
        shared_mat.metalness = val
        status.set(f"Metalness updated to {val:.2f}")

    def _on_emissive_input(ev) -> None:
        val = max(0.0, float(getattr(ev, "value", 0.0)))
        emissive_int.set(val)
        shared_mat.emissive_intensity = val
        status.set(f"Emissive intensity updated to {val:.2f}")

    def _on_opacity_input(ev) -> None:
        val = max(0.0, min(1.0, float(getattr(ev, "value", 1.0))))
        opacity_val.set(val)
        _active_mat().opacity = val
        if val < 1.0:
            transparent_on.set(True)
            _active_mat().transparent = True
        status.set(f"Opacity updated to {val:.2f}")

    def _set_mode(kind: str) -> None:
        mode_label.set(kind)
        if kind == "standard":
            primary_mesh.material = shared_mat
        elif kind == "basic":
            primary_mesh.material = basic_mat
        elif kind == "phong":
            primary_mesh.material = phong_mat
        elif kind == "normal":
            primary_mesh.material = normal_mat
        status.set(f"Primary mesh switched to {kind} material")

    def _toggle_wireframe(_e=None) -> None:
        nv = not wireframe_on.peek()
        wireframe_on.set(nv)
        _active_mat().wireframe = nv
        status.set(f"Wireframe={'ON' if nv else 'OFF'}")

    def _toggle_transparent(_e=None) -> None:
        nt = not transparent_on.peek()
        transparent_on.set(nt)
        mat = _active_mat()
        mat.transparent = nt
        if nt and mat.opacity >= 0.99:
            mat.opacity = 0.45
            opacity_val.set(0.45)
        elif not nt:
            mat.opacity = 1.0
            opacity_val.set(1.0)
        status.set(f"Transparent={'ON' if nt else 'OFF'} opacity={mat.opacity:.2f}")

    def _toggle_double_sided(_e=None) -> None:
        nd = not double_sided_on.peek()
        double_sided_on.set(nd)
        _active_mat().double_sided = nd
        status.set(f"Double-sided={'ON' if nd else 'OFF'}")

    def _clone_for_twin(_e=None) -> None:
        cloned = shared_mat.clone()
        cloned.color = "#22c55e"
        cloned.roughness = 0.25
        twin_mesh.material = cloned
        cloned_done.set(True)
        status.set(f"Cloned shared_mat -> {cloned.id} (#22c55e) on twin box")

    def _toggle_texture(_e=None) -> None:
        nxt = not texture_on.peek()
        texture_on.set(nxt)
        textured_mat.map = checker_tex if nxt else None
        status.set(f"Checkerboard DataTexture {'ON' if nxt else 'OFF'}")

    return pf.Page(
        pf.Container(
            pf.Column(
                pf.Heading("PyFront H4.2 — 3D Material Lab", level=2),
                pf.Text(lambda: status.value, test_id="ml-status"),
                pf.Row(
                    pf.Button(
                        "Standard PBR",
                        on_click=lambda _e: _set_mode("standard"),
                        test_id="btn-mode-standard",
                    ),
                    pf.Button(
                        "Basic Unlit",
                        on_click=lambda _e: _set_mode("basic"),
                        test_id="btn-mode-basic",
                    ),
                    pf.Button(
                        "Phong Specular",
                        on_click=lambda _e: _set_mode("phong"),
                        test_id="btn-mode-phong",
                    ),
                    pf.Button(
                        "Normal Debug",
                        on_click=lambda _e: _set_mode("normal"),
                        test_id="btn-mode-normal",
                    ),
                    gap="sm",
                ),
                pf.Row(
                    pf.Button(
                        lambda: f"Wireframe: {'ON' if wireframe_on.value else 'OFF'}",
                        on_click=_toggle_wireframe,
                        test_id="btn-toggle-wireframe",
                    ),
                    pf.Button(
                        lambda: f"Transparent: {'ON' if transparent_on.value else 'OFF'}",
                        on_click=_toggle_transparent,
                        test_id="btn-toggle-transparent",
                    ),
                    pf.Button(
                        lambda: f"Double Sided: {'ON' if double_sided_on.value else 'OFF'}",
                        on_click=_toggle_double_sided,
                        test_id="btn-toggle-double-sided",
                    ),
                    pf.Button(
                        "Clone Shared Material -> Green Twin",
                        on_click=_clone_for_twin,
                        test_id="btn-clone-shared",
                    ),
                    pf.Button(
                        lambda: f"Checker Texture: {'ON' if texture_on.value else 'OFF'}",
                        on_click=_toggle_texture,
                        test_id="btn-toggle-texture",
                    ),
                    gap="sm",
                ),
                pf.Row(
                    pf.Input(
                        label="Base Color",
                        type="color",
                        value=color_hex,
                        on_input=_on_color_input,
                        test_id="ml-color",
                    ),
                    pf.Input(
                        label="Roughness",
                        type="range",
                        min_value=0.0,
                        max_value=1.0,
                        step=0.05,
                        value=roughness_val,
                        on_input=_on_roughness_input,
                        test_id="ml-roughness",
                    ),
                    pf.Input(
                        label="Metalness",
                        type="range",
                        min_value=0.0,
                        max_value=1.0,
                        step=0.05,
                        value=metalness_val,
                        on_input=_on_metalness_input,
                        test_id="ml-metalness",
                    ),
                    pf.Input(
                        label="Emissive Intensity",
                        type="range",
                        min_value=0.0,
                        max_value=2.0,
                        step=0.1,
                        value=emissive_int,
                        on_input=_on_emissive_input,
                        test_id="ml-emissive",
                    ),
                    pf.Input(
                        label="Opacity",
                        type="range",
                        min_value=0.0,
                        max_value=1.0,
                        step=0.05,
                        value=opacity_val,
                        on_input=_on_opacity_input,
                        test_id="ml-opacity",
                    ),
                    gap="md",
                ),
                pf.Card(view.to_vnode()),
                gap="md",
            ),
            max_width="960px",
        )
    )


if __name__ == "__main__":
    app.run()
