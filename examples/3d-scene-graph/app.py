"""Phase H4.1 Reference Application: PyFront Python-Owned 3D Scene Graph & Transforms.

Demonstrates primitive geometries, nested `Group` hierarchies, independent & group
transformations, reparenting, shared geometry safety, visibility, dynamic object
insertion/removal, custom binary `BufferGeometry`, and live world-space queries.
"""

from __future__ import annotations

import math

import pyfront as pf
from pyfront.graphics3d import (
    AmbientLight,
    AxesHelper,
    BoxGeometry,
    BufferGeometry,
    CapsuleGeometry,
    ConeGeometry,
    CylinderGeometry,
    DirectionalLight,
    GridHelper,
    Group,
    Line,
    LineBasicMaterial,
    Mesh,
    PerspectiveCamera,
    PlaneGeometry,
    Points,
    PointsMaterial,
    Scene,
    SphereGeometry,
    StandardMaterial,
    TorusGeometry,
    View3D,
)

app = pf.App(title="PyFront H4.1 Scene Graph Showcase", debug=True)


@app.page("/")
def home() -> pf.VNode:
    rig_pos_x = pf.state(0.0)
    arm_deg_y = pf.state(0.0)
    rig_scale = pf.state(1.0)
    arm_visible = pf.state(True)
    sat_count = pf.state(0)
    reparented_to_root = pf.state(False)
    status = pf.state("Ready — inspect nested groups, transforms, shared geometry & binary meshes")

    shared_box = BoxGeometry(0.85, 0.85, 0.85, id="shared-box-geom")
    mat_purple = StandardMaterial(color="#8B5CF6", roughness=0.45, metalness=0.2)
    mat_emerald = StandardMaterial(color="#22C55E", roughness=0.4, metalness=0.15)
    mat_amber = StandardMaterial(color="#F59E0B", roughness=0.35, metalness=0.25)
    mat_sky = StandardMaterial(color="#38BDF8", roughness=0.5, metalness=0.1)

    child_cube = Mesh(shared_box, mat_purple, position=(1.2, 0.6, 0.0), id="sg-child-cube")
    twin_cube = Mesh(shared_box, mat_amber, position=(-2.0, 0.6, -1.0), id="sg-twin-cube")
    orbit_sphere = Mesh(
        SphereGeometry(radius=0.42), mat_emerald, position=(-1.1, 0.7, 0.5), id="sg-sphere"
    )
    satellite = Mesh(
        ConeGeometry(radius=0.32, height=0.8),
        mat_sky,
        position=(0.0, 1.5, 0.0),
        id="sg-satellite",
    )

    arm_group = Group(
        child_cube,
        orbit_sphere,
        satellite,
        position=(0.0, 0.3, 0.0),
        visible=arm_visible,
        name="ArmGroup",
        id="sg-arm",
    )
    rig_group = Group(
        arm_group,
        Mesh(
            CylinderGeometry(0.28, 0.4, 0.9),
            mat_sky,
            position=(0.0, 0.45, 0.0),
            id="sg-pedestal",
        ),
        position=(0.0, 0.0, 0.0),
        name="RigGroup",
        id="sg-rig",
    )

    # Additional primitives & helpers
    torus = Mesh(
        TorusGeometry(radius=0.55, tube=0.16),
        mat_amber,
        position=(2.4, 0.75, -1.2),
        rotation=(0.5, 0.3, 0.0),
        id="sg-torus",
    )
    capsule = Mesh(
        CapsuleGeometry(radius=0.25, length=0.6),
        mat_emerald,
        position=(-2.4, 0.7, 1.0),
        id="sg-capsule",
    )
    ground = Mesh(
        PlaneGeometry(width=10.0, height=10.0),
        StandardMaterial(color="#1E293B", roughness=0.9, metalness=0.05),
        rotation=(-math.pi / 2.0, 0.0, 0.0),
        position=(0.0, -0.02, 0.0),
        id="sg-ground",
    )

    # Custom binary BufferGeometry triangle mesh + Line + Points
    custom_geom = BufferGeometry(
        positions=(
            0.0, 1.2, 0.0,
            -0.7, 0.0, 0.4,
            0.7, 0.0, 0.4,
        ),
        indices=(0, 1, 2),
        id="sg-custom-tri",
    )
    custom_mesh = Mesh(
        custom_geom,
        StandardMaterial(color="#EC4899", double_sided=True),
        position=(0.0, 0.1, -2.2),
        id="sg-custom-mesh",
    )
    axis_line = Line(
        BufferGeometry(positions=(-1.5, 0.05, 2.0, 1.5, 0.05, 2.0)),
        LineBasicMaterial(color="#38BDF8"),
        id="sg-line",
    )
    cloud = Points(
        BufferGeometry(positions=(-0.4, 2.2, 0.0, 0.0, 2.4, 0.2, 0.4, 2.1, -0.2)),
        PointsMaterial(color="#FDE047", size=0.14),
        id="sg-points",
    )

    scene = Scene(
        AmbientLight(intensity=0.7),
        DirectionalLight(intensity=1.4, position=(5.0, 8.0, 6.0)),
        GridHelper(size=10.0, divisions=10, id="sg-grid"),
        AxesHelper(size=1.2, id="sg-axes"),
        ground,
        rig_group,
        twin_cube,
        torus,
        capsule,
        custom_mesh,
        axis_line,
        cloud,
        background="#0B1120",
    )
    cam = PerspectiveCamera(fov=45, position=(4.8, 3.8, 6.2), target=(0.0, 0.6, 0.0))
    view = View3D(scene=scene, camera=cam, width=720, height=400, test_id="sg-view3d")

    dynamic_nodes: list[Mesh] = []
    world_readout = pf.state("")

    def _refresh_world() -> None:
        wp = child_cube.world_position()
        world_readout.set(f"({wp.x:.2f}, {wp.y:.2f}, {wp.z:.2f})")

    _refresh_world()

    def _move_rig(_e=None) -> None:
        nx = round(rig_pos_x.peek() + 0.6, 2)
        if nx > 1.8:
            nx = -1.2
        rig_pos_x.set(nx)
        rig_group.position = (nx, 0.0, 0.0)
        _refresh_world()
        status.set(f"Moved RigGroup to x={nx}")

    def _rotate_arm(_e=None) -> None:
        nd = (arm_deg_y.peek() + 30.0) % 360.0
        arm_deg_y.set(nd)
        arm_group.rotation_degrees = (0.0, nd, 0.0)
        _refresh_world()
        status.set(f"Rotated ArmGroup to {nd:.0f} deg")

    def _toggle_scale(_e=None) -> None:
        ns = 1.25 if abs(rig_scale.peek() - 1.0) < 0.05 else 1.0
        rig_scale.set(ns)
        rig_group.scale = (ns, ns, ns)
        _refresh_world()
        status.set(f"Scaled RigGroup to {ns}x")

    def _move_child(_e=None) -> None:
        px, py, pz = child_cube.position
        child_cube.position = (round(px + 0.3, 2), py, pz)
        _refresh_world()
        status.set(f"Moved child cube locally to x={child_cube.position[0]}")

    def _toggle_reparent(_e=None) -> None:
        to_root = not reparented_to_root.peek()
        reparented_to_root.set(to_root)
        if to_root:
            scene.add(satellite)
            status.set("Reparented satellite -> Scene root")
        else:
            arm_group.add(satellite)
            status.set("Reparented satellite -> ArmGroup")
        _refresh_world()

    def _toggle_arm_vis(_e=None) -> None:
        nv = not arm_visible.peek()
        arm_visible.set(nv)
        arm_group.visible = nv
        status.set(f"ArmGroup visible={nv}")

    def _add_satellite(_e=None) -> None:
        idx = len(dynamic_nodes)
        m = Mesh(
            shared_box,
            mat_sky,
            position=(-1.8 + idx * 0.9, 1.8, 1.4),
            scale=(0.45, 0.45, 0.45),
            id=f"sg-dyn-{idx}",
        )
        dynamic_nodes.append(m)
        scene.add(m)
        sat_count.set(len(dynamic_nodes))
        status.set(f"Inserted {m.id} (shared_box refs={shared_box.ref_count})")

    def _remove_satellite(_e=None) -> None:
        if not dynamic_nodes:
            return
        m = dynamic_nodes.pop()
        m.dispose()
        sat_count.set(len(dynamic_nodes))
        status.set(f"Removed & disposed {m.id} (shared_box refs={shared_box.ref_count})")

    def _replace_twin_geom(_e=None) -> None:
        twin_cube.geometry = SphereGeometry(radius=0.5)
        status.set(f"Replaced twin geometry (shared_box refs={shared_box.ref_count})")

    def _morph_custom_buf(_e=None) -> None:
        custom_geom.update_attribute(
            "position",
            (0.0, 1.8, 0.0, -0.9, 0.0, 0.5, 0.9, 0.0, 0.5),
            3,
        )
        status.set("Updated custom BufferGeometry vertices via binary transfer")

    return pf.Page(
        pf.Column(
            pf.Heading("PyFront H4.1 Scene Graph Showcase"),
            pf.Row(
                pf.Button("Move Rig", test_id="btn-move-rig", on_click=_move_rig),
                pf.Button("Rotate Arm +30°", test_id="btn-rot-arm", on_click=_rotate_arm),
                pf.Button("Scale Rig", test_id="btn-scale-rig", on_click=_toggle_scale),
                pf.Button("Move Child", test_id="btn-move-child", on_click=_move_child),
                pf.Button("Reparent Satellite", test_id="btn-reparent", on_click=_toggle_reparent),
                pf.Button("Toggle Arm Vis", test_id="btn-vis", on_click=_toggle_arm_vis),
                pf.Button("+ Insert Mesh", test_id="btn-add", on_click=_add_satellite),
                pf.Button("- Remove Mesh", test_id="btn-rem", on_click=_remove_satellite),
                pf.Button("Swap Twin Geom", test_id="btn-swap-geom", on_click=_replace_twin_geom),
                pf.Button("Morph BufferGeom", test_id="btn-morph", on_click=_morph_custom_buf),
            ),
            view,
            pf.Text(
                lambda: (
                    f"ChildWorld={world_readout.value} | Sats={sat_count.value} | "
                    f"Reparented={reparented_to_root.value} | {status.value}"
                ),
                test_id="sg-status",
            ),
        )
    )
