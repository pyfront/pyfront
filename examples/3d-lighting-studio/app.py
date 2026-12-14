"""Phase H4.2 Reference App: PyFront 3D Lighting, Shadows & Environment Studio.

Demonstrates AmbientLight, HemisphereLight, DirectionalLight, PointLight, SpotLight,
opt-in ShadowConfig with Low/Medium/High quality presets, object cast_shadow /
receive_shadow, Linear & Exp2 Fog, tone mapping, exposure, and background updates.
"""

from __future__ import annotations

import pyfront as pf
from pyfront.graphics3d import (
    AmbientLight,
    BoxGeometry,
    DirectionalLight,
    Fog,
    FogExp2,
    HemisphereLight,
    Mesh,
    PerspectiveCamera,
    PlaneGeometry,
    PointLight,
    RendererConfig,
    Scene,
    ShadowConfig,
    SphereGeometry,
    SpotLight,
    StandardMaterial,
    View3D,
)

app = pf.App(title="PyFront H4.2 3D Lighting & Environment Studio", debug=True)


@app.page("/")
def home() -> pf.VNode:
    ambient_on = pf.state(True)
    hemi_on = pf.state(True)
    dir_on = pf.state(True)
    point_on = pf.state(False)
    spot_on = pf.state(False)
    shadows_on = pf.state(True)
    fog_mode = pf.state("none")
    tone_mode = pf.state("aces")
    exposure_val = pf.state(1.0)
    dark_bg = pf.state(True)
    status = pf.state("Ready — inspect lights, shadows, fog, and tone mapping")

    ambient = AmbientLight(color="#cbd5e1", intensity=0.25, visible=ambient_on, id="ls-ambient")
    hemi = HemisphereLight(
        sky_color="#bae6fd", ground_color="#334155", intensity=0.45, visible=hemi_on, id="ls-hemi"
    )
    dir_light = DirectionalLight(
        color="#fff7ed",
        intensity=2.4,
        position=(3.5, 5.5, 3.0),
        target=(0.0, 0.8, 0.0),
        shadow=ShadowConfig(enabled=True, quality="medium"),
        visible=dir_on,
        id="ls-dir",
    )
    point_light = PointLight(
        color="#38bdf8",
        intensity=14.0,
        distance=14.0,
        position=(-2.2, 2.2, 1.5),
        visible=point_on,
        id="ls-point",
    )
    spot_light = SpotLight(
        color="#f472b6",
        intensity=35.0,
        distance=18.0,
        angle=0.55,
        penumbra=0.35,
        position=(2.4, 3.8, 2.2),
        target=(0.0, 0.8, 0.0),
        visible=spot_on,
        id="ls-spot",
    )

    hero_sphere = Mesh(
        SphereGeometry(radius=0.85, width_segments=32, height_segments=24),
        StandardMaterial(color="#e2e8f0", roughness=0.4, metalness=0.1, id="ls-sphere-mat"),
        position=(-0.8, 1.15, 0.0),
        cast_shadow=True,
        receive_shadow=False,
        id="ls-hero-sphere",
    )
    hero_box = Mesh(
        BoxGeometry(1.1, 1.4, 1.1),
        StandardMaterial(color="#a78bfa", roughness=0.45, metalness=0.15, id="ls-box-mat"),
        position=(1.1, 0.7, -0.3),
        cast_shadow=True,
        receive_shadow=True,
        id="ls-hero-box",
    )
    distant_pillar = Mesh(
        BoxGeometry(1.2, 3.0, 1.2),
        StandardMaterial(color="#64748b", roughness=0.65, id="ls-pillar-mat"),
        position=(-2.5, 1.5, -7.0),
        cast_shadow=False,
        receive_shadow=False,
        id="ls-distant-pillar",
    )
    ground = Mesh(
        PlaneGeometry(width=24.0, height=24.0),
        StandardMaterial(color="#475569", roughness=0.88, metalness=0.05, id="ls-ground-mat"),
        rotation=(-1.57079632679, 0.0, 0.0),
        position=(0.0, 0.0, 0.0),
        cast_shadow=False,
        receive_shadow=True,
        id="ls-ground",
    )

    scene = Scene(
        ambient,
        hemi,
        dir_light,
        point_light,
        spot_light,
        hero_sphere,
        hero_box,
        distant_pillar,
        ground,
        background="#0f172a",
    )
    cam = PerspectiveCamera(fov=45, position=(0.4, 3.2, 6.2), target=(0.0, 0.85, 0.0))
    view = View3D(
        scene=scene,
        camera=cam,
        width=720,
        height=400,
        renderer_config=RendererConfig(tone_mapping="aces", tone_mapping_exposure=1.0),
        test_id="ls-view3d",
    )

    def _toggle_ambient(_e=None) -> None:
        nv = not ambient_on.peek()
        ambient_on.set(nv)
        status.set(f"AmbientLight={'ON' if nv else 'OFF'}")

    def _toggle_hemi(_e=None) -> None:
        nv = not hemi_on.peek()
        hemi_on.set(nv)
        status.set(f"HemisphereLight={'ON' if nv else 'OFF'}")

    def _toggle_dir(_e=None) -> None:
        nv = not dir_on.peek()
        dir_on.set(nv)
        status.set(f"DirectionalLight={'ON' if nv else 'OFF'}")

    def _toggle_point(_e=None) -> None:
        nv = not point_on.peek()
        point_on.set(nv)
        status.set(f"PointLight={'ON' if nv else 'OFF'}")

    def _toggle_spot(_e=None) -> None:
        nv = not spot_on.peek()
        spot_on.set(nv)
        status.set(f"SpotLight={'ON' if nv else 'OFF'}")

    def _toggle_shadows(_e=None) -> None:
        nv = not shadows_on.peek()
        shadows_on.set(nv)
        dir_light.shadow.enabled = nv
        status.set(f"Directional shadows={'ON' if nv else 'OFF'}")

    def _set_shadow_quality(q: str) -> None:
        if q == "low":
            dir_light.shadow.quality = "low"
        elif q == "high":
            dir_light.shadow.quality = "high"
        else:
            dir_light.shadow.quality = "medium"
        status.set(f"Shadow map quality={q} size={dir_light.shadow.map_size}")

    def _move_dir_light(_e=None) -> None:
        px = -3.8 if dir_light.position[0] > 0 else 3.5
        dir_light.position = (px, 5.2, 3.0)
        status.set(f"Moved DirectionalLight to x={px}")

    def _set_fog(kind: str) -> None:
        fog_mode.set(kind)
        if kind == "linear":
            scene.fog = Fog(color="#334155", near=2.5, far=12.0)
        elif kind == "exp2":
            scene.fog = FogExp2(color="#334155", density=0.12)
        else:
            scene.fog = None
        status.set(f"Fog mode={kind}")

    def _set_tone_mapping(mode: str) -> None:
        tone_mode.set(mode)
        if mode == "reinhard":
            view.tone_mapping = "reinhard"
        elif mode == "none":
            view.tone_mapping = "none"
        else:
            view.tone_mapping = "aces"
        status.set(f"ToneMapping={view.tone_mapping}")

    def _on_exposure(ev) -> None:
        val = max(0.1, float(getattr(ev, "value", 1.0)))
        exposure_val.set(val)
        view.tone_mapping_exposure = val
        status.set(f"Exposure={val:.2f}")

    def _toggle_bg(_e=None) -> None:
        nxt = not dark_bg.peek()
        dark_bg.set(nxt)
        scene.background = "#0f172a" if nxt else "#dbeafe"
        status.set(f"Background={'dark' if nxt else 'sky'}")

    return pf.Page(
        pf.Container(
            pf.Column(
                pf.Heading("PyFront H4.2 — 3D Lighting, Shadows & Environment Studio", level=2),
                pf.Text(lambda: status.value, test_id="ls-status"),
                pf.Row(
                    pf.Button(
                        lambda: f"Ambient: {'ON' if ambient_on.value else 'OFF'}",
                        on_click=_toggle_ambient,
                        test_id="btn-toggle-ambient",
                    ),
                    pf.Button(
                        lambda: f"Hemisphere: {'ON' if hemi_on.value else 'OFF'}",
                        on_click=_toggle_hemi,
                        test_id="btn-toggle-hemi",
                    ),
                    pf.Button(
                        lambda: f"Directional: {'ON' if dir_on.value else 'OFF'}",
                        on_click=_toggle_dir,
                        test_id="btn-toggle-dir",
                    ),
                    pf.Button(
                        lambda: f"PointLight: {'ON' if point_on.value else 'OFF'}",
                        on_click=_toggle_point,
                        test_id="btn-toggle-point",
                    ),
                    pf.Button(
                        lambda: f"SpotLight: {'ON' if spot_on.value else 'OFF'}",
                        on_click=_toggle_spot,
                        test_id="btn-toggle-spot",
                    ),
                    gap="sm",
                ),
                pf.Row(
                    pf.Button(
                        lambda: f"Shadows: {'ON' if shadows_on.value else 'OFF'}",
                        on_click=_toggle_shadows,
                        test_id="btn-toggle-shadows",
                    ),
                    pf.Button(
                        "Shadow Low",
                        on_click=lambda _e: _set_shadow_quality("low"),
                        test_id="btn-shadow-low",
                    ),
                    pf.Button(
                        "Shadow Med",
                        on_click=lambda _e: _set_shadow_quality("medium"),
                        test_id="btn-shadow-med",
                    ),
                    pf.Button(
                        "Shadow High",
                        on_click=lambda _e: _set_shadow_quality("high"),
                        test_id="btn-shadow-high",
                    ),
                    pf.Button(
                        "Flip Key Light Side",
                        on_click=_move_dir_light,
                        test_id="btn-move-dir-light",
                    ),
                    gap="sm",
                ),
                pf.Row(
                    pf.Button(
                        "Fog None",
                        on_click=lambda _e: _set_fog("none"),
                        test_id="btn-fog-none",
                    ),
                    pf.Button(
                        "Linear Fog",
                        on_click=lambda _e: _set_fog("linear"),
                        test_id="btn-fog-linear",
                    ),
                    pf.Button(
                        "Exp2 Fog",
                        on_click=lambda _e: _set_fog("exp2"),
                        test_id="btn-fog-exp2",
                    ),
                    pf.Button(
                        "TM: ACES",
                        on_click=lambda _e: _set_tone_mapping("aces"),
                        test_id="btn-tm-aces",
                    ),
                    pf.Button(
                        "TM: Reinhard",
                        on_click=lambda _e: _set_tone_mapping("reinhard"),
                        test_id="btn-tm-reinhard",
                    ),
                    pf.Button(
                        "TM: None",
                        on_click=lambda _e: _set_tone_mapping("none"),
                        test_id="btn-tm-none",
                    ),
                    pf.Button(
                        "Toggle Background",
                        on_click=_toggle_bg,
                        test_id="btn-bg-toggle",
                    ),
                    pf.Input(
                        label="Exposure",
                        type="range",
                        min_value=0.2,
                        max_value=2.5,
                        step=0.1,
                        value=exposure_val,
                        on_input=_on_exposure,
                        test_id="ls-exposure",
                    ),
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
