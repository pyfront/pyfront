"""Phase H4.3–H4.6 Interactive 3D Playground Showcase.

Combines Perspective/Orthographic cameras, OrbitControls, TransformControls gizmo,
Raycast object picking & hover, in-memory glTF/GLB Model3D, browser-driven 60fps
Animation3D timelines, and 250-cube single-draw-call InstancedMesh backdrop.
"""

from __future__ import annotations

import math

import pyfront as pf
from pyfront.graphics3d import (
    AmbientLight,
    Animation3D,
    AnimationClip3D,
    BoxGeometry,
    DirectionalLight,
    GridHelper,
    InstancedMesh,
    KeyframeTrack3D,
    Mesh,
    Model3D,
    OrbitControls,
    OrthographicCamera,
    PerspectiveCamera,
    Scene,
    Selection3D,
    SphereGeometry,
    StandardMaterial,
    TransformControls,
    View3D,
    make_minimal_glb,
)

app = pf.App(title="PyFront H4.3-H4.6 Interactive 3D Playground", debug=True)


@app.page("/")
def home() -> pf.VNode:
    cam_mode = pf.state("perspective")
    status = pf.state("Ready — click 3D objects, orbit/zoom, or animate")
    clicked_info = pf.state("Picked: none")
    hover_info = pf.state("Hover: none")
    model_info = pf.state("GLB: loading...")
    anim_done_count = pf.state(0)
    auto_rot = pf.state(False)
    gizmo_mode = pf.state("translate")

    selection = Selection3D()

    hero_cube = Mesh(
        BoxGeometry(1.1, 1.1, 1.1),
        StandardMaterial(color="#8b5cf6", roughness=0.35, metalness=0.2, id="pg-cube-mat"),
        position=(-1.2, 0.75, 0.0),
        id="pg-hero-cube",
        on_click=lambda ev: (
            selection.select("pg-hero-cube"),
            clicked_info.set(f"Picked: pg-hero-cube @ dist={ev.distance or 0:.2f}"),
            status.set("Selected Hero Cube via 3D raycast"),
        ),
        on_pointer_enter=lambda _ev: hover_info.set("Hover: pg-hero-cube"),
        on_pointer_leave=lambda _ev: hover_info.set("Hover: none"),
    )

    orbit_sphere = Mesh(
        SphereGeometry(0.65, width_segments=28, height_segments=20),
        StandardMaterial(color="#22c55e", roughness=0.3, metalness=0.25, id="pg-sphere-mat"),
        position=(1.2, 0.75, 0.0),
        id="pg-orbit-sphere",
        on_click=lambda ev: (
            selection.select("pg-orbit-sphere"),
            clicked_info.set(f"Picked: pg-orbit-sphere @ dist={ev.distance or 0:.2f}"),
            status.set("Selected Green Sphere via 3D raycast"),
        ),
        on_pointer_enter=lambda _ev: hover_info.set("Hover: pg-orbit-sphere"),
        on_pointer_leave=lambda _ev: hover_info.set("Hover: none"),
    )

    glb_bytes = make_minimal_glb(base_color_rgba=(0.22, 0.74, 0.97, 1.0), name="PyFrontPrism")
    glb_model = Model3D.from_bytes(
        glb_bytes,
        position=(0.0, 0.85, -1.6),
        id="pg-glb-model",
        on_load=lambda info: model_info.set(
            f"GLB: loaded meshes={info.get('mesh_count', 0)}"
        ),
        on_click=lambda _ev: clicked_info.set("Picked: pg-glb-model"),
    )

    # 250 instanced tiles in 1 draw call
    inst_geom = BoxGeometry(0.22, 0.08, 0.22)
    inst_mat = StandardMaterial(color="#ffffff", roughness=0.6, id="pg-inst-mat")
    inst_grid = InstancedMesh(inst_geom, inst_mat, count=250, id="pg-inst-grid")
    for idx in range(250):
        gx = (idx % 25) * 0.45 - 5.4
        gz = (idx // 25) * 0.45 - 6.8
        inst_grid.set_transform_at(idx, position=(gx, -0.05, gz))
        inst_grid.set_color_at(idx, "#38bdf8" if (idx % 2 == 0) else "#6366f1")

    persp_cam = PerspectiveCamera(fov=45, position=(0.0, 2.8, 5.2), target=(0.0, 0.75, 0.0))
    ortho_cam = OrthographicCamera(
        frustum_height=5.5, position=(0.0, 2.8, 5.2), target=(0.0, 0.75, 0.0)
    )
    orbit = OrbitControls(enable_damping=True, damping_factor=0.08, target=(0.0, 0.75, 0.0))
    tctrl = TransformControls(object=hero_cube, mode="translate", enabled=False)

    bob_clip = AnimationClip3D(
        "SphereBob",
        [
            KeyframeTrack3D(
                orbit_sphere,
                "position",
                [(0.0, (1.2, 0.75, 0.0)), (0.6, (1.2, 1.55, 0.0)), (1.2, (1.2, 0.75, 0.0))],
            ),
            KeyframeTrack3D(
                hero_cube,
                "rotation",
                [(0.0, (0.0, 0.0, 0.0)), (1.2, (0.0, math.pi, 0.0))],
            ),
        ],
    )
    anim = Animation3D(
        bob_clip,
        loop="repeat",
        auto_play=True,
        on_loop=lambda _ev: anim_done_count.set(anim_done_count.peek() + 1),
        id="pg-anim-bob",
    )

    scene = Scene(
        AmbientLight(intensity=0.65),
        DirectionalLight(intensity=1.6, position=(4.0, 7.0, 5.0)),
        GridHelper(size=12.0, divisions=12),
        hero_cube,
        orbit_sphere,
        glb_model,
        inst_grid,
        background="#0b1120",
    )

    view = View3D(
        scene=scene,
        camera=persp_cam,
        controls=orbit,
        transform_controls=tctrl,
        animations=[anim],
        width=720,
        height=400,
        on_pointer_miss=lambda _ev: (
            selection.clear(),
            clicked_info.set("Picked: none (background miss)"),
        ),
        test_id="pg-view3d",
    )

    def _toggle_cam(_e=None) -> None:
        if cam_mode.peek() == "perspective":
            cam_mode.set("orthographic")
            view.camera = ortho_cam
            status.set("Switched to OrthographicCamera")
        else:
            cam_mode.set("perspective")
            view.camera = persp_cam
            status.set("Switched to PerspectiveCamera")

    def _reset_orbit(_e=None) -> None:
        orbit.reset()
        status.set("OrbitControls reset")

    def _toggle_auto_rotate(_e=None) -> None:
        nxt = not auto_rot.peek()
        auto_rot.set(nxt)
        orbit.auto_rotate = nxt
        status.set(f"AutoRotate={'ON' if nxt else 'OFF'}")

    def _cycle_gizmo(_e=None) -> None:
        if not tctrl.enabled:
            tctrl.enabled = True
            gizmo_mode.set("translate")
            tctrl.mode = "translate"
        elif gizmo_mode.peek() == "translate":
            gizmo_mode.set("rotate")
            tctrl.mode = "rotate"
        else:
            tctrl.enabled = False
            gizmo_mode.set("off")
        status.set(f"Gizmo mode={gizmo_mode.peek()}")

    return pf.Page(
        pf.Container(
            pf.Column(
                pf.Heading("PyFront H4.3–H4.6 Interactive 3D Playground", level=2),
                pf.Text(lambda: status.value, test_id="pg-status"),
                pf.Row(
                    pf.Text(lambda: clicked_info.value, test_id="pg-picked"),
                    pf.Text(lambda: hover_info.value, test_id="pg-hover"),
                    pf.Text(lambda: model_info.value, test_id="pg-model"),
                    pf.Text(lambda: f"AnimLoops: {anim_done_count.value}", test_id="pg-loops"),
                    gap="md",
                ),
                pf.Row(
                    pf.Button(
                        lambda: f"Camera: {cam_mode.value}",
                        on_click=_toggle_cam,
                        test_id="btn-toggle-cam",
                    ),
                    pf.Button("Reset Orbit", on_click=_reset_orbit, test_id="btn-reset-orbit"),
                    pf.Button(
                        lambda: f"AutoRotate: {'ON' if auto_rot.value else 'OFF'}",
                        on_click=_toggle_auto_rotate,
                        test_id="btn-auto-rotate",
                    ),
                    pf.Button(
                        lambda: f"Gizmo: {gizmo_mode.value}",
                        on_click=_cycle_gizmo,
                        test_id="btn-gizmo",
                    ),
                    pf.Button("Pause Anim", on_click=lambda _e: anim.pause(), test_id="btn-pause"),
                    pf.Button("Play Anim", on_click=lambda _e: anim.play(), test_id="btn-play"),
                    gap="sm",
                ),
                pf.Card(view.to_vnode()),
                gap="md",
            ),
            max_width="960px",
        )
    )


if __name__ == "__main__":
    app.run()
