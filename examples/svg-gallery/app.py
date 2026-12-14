"""Phase H2 Reference Application B: Interactive SVG Vector Illustration Gallery."""

from __future__ import annotations

from typing import Any

import pyfront as pf
from pyfront.svg import (
    SVG,
    Circle,
    Desc,
    Filter,
    LinearGradient,
    Path,
    Polygon,
    RadialGradient,
    Rect,
    SVGDefs,
    SVGGroup,
    SVGTransform,
    Text,
    Title,
)

app = pf.App(title="PyFront H2 SVG Illustration Gallery", debug=True)


@app.page("/")
def home() -> pf.VNode:
    palettes = {
        "violet": ("#8B5CF6", "#EC4899", "#38BDF8"),
        "emerald": ("#10B981", "#22D3EE", "#A3E635"),
        "amber": ("#F59E0B", "#EF4444", "#FDE047"),
    }
    palette_name = pf.state("violet")
    scene_choice = pf.state("constellation")
    shadow_enabled = pf.state(True)
    rotation = pf.state(0)

    primary = pf.computed(lambda: palettes[palette_name.value][0])
    secondary = pf.computed(lambda: palettes[palette_name.value][1])
    accent = pf.computed(lambda: palettes[palette_name.value][2])
    group_tx = pf.computed(lambda: SVGTransform().translate(280, 170).rotate(rotation.value))
    shadow_attr = pf.computed(lambda: "url(#gal-shadow)" if shadow_enabled.value else "none")

    gal_grad = LinearGradient(
        stops=[(0.0, primary), (1.0, secondary)],
        id="gal-grad",
    )
    gal_glow = RadialGradient(
        stops=[(0.0, accent), (1.0, "rgba(15,23,42,0.0)")],
        id="gal-halo",
    )
    gal_shadow = Filter(drop_shadow=(0, 8, 12, "rgba(0,0,0,0.45)"), id="gal-shadow")

    constellation_pts = [(110, 90), (200, 60), (280, 170), (390, 95), (465, 210), (190, 245)]
    badge = SVG(
        Title("PyFront Curated Vector Illustration"),
        Desc("Responsive viewBox SVG artwork controlled reactively by Python"),
        SVGDefs(gal_grad, gal_glow, gal_shadow),
        Rect(x=0, y=0, width=560, height=340, rx=18, fill="#0B1120"),
        Circle(cx=280, cy=170, r=145, fill=gal_glow),
        SVGGroup(
            Polygon(
                points=[(-85, 0), (0, -85), (85, 0), (0, 85)],
                fill=gal_grad,
                stroke="#F8FAFC",
                stroke_width=2.5,
                filter=shadow_attr,
            ),
            Circle(cx=0, cy=0, r=36, fill=accent, opacity=0.9),
            transform=group_tx,
            id="gal-centerpiece",
        ),
        Path(
            d=(
                f"M {constellation_pts[0][0]} {constellation_pts[0][1]} "
                + " ".join(f"L {px} {py}" for px, py in constellation_pts[1:])
            ),
            stroke=accent,
            stroke_width=2,
            stroke_dasharray="5 5",
            fill="none",
        ),
        *[
            Circle(
                cx=px,
                cy=py,
                r=7,
                fill=secondary,
                stroke="#FFFFFF",
                stroke_width=1.5,
                on_click=lambda _ev, idx=idx: scene_choice.set(f"Star Node #{idx + 1}"),
            )
            for idx, (px, py) in enumerate(constellation_pts)
        ],
        Path(
            stroke=primary,
            stroke_width=4,
            fill="none",
            opacity=0.85,
        )
        .move_to(40, 290)
        .bezier_to(180, 230, 360, 330, 520, 270),
        Text(
            lambda: f"Theme: {palette_name.value.title()} | Focus: {scene_choice.value}",
            x=24,
            y=318,
            font_size=14,
            fill="#E2E8F0",
            id="gal-caption",
        ),
        width=560,
        height=340,
        view_box="0 0 560 340",
        responsive=True,
        test_id="h2-gallery-svg",
    )

    async def _export_svg(_ev: Any = None) -> None:
        await badge.export_svg("pyfront-gallery-art.svg")

    return pf.Page(
        pf.Column(
            pf.Heading("PyFront H2 SVG Illustration Gallery"),
            pf.Row(
                pf.Button("Cosmic Violet", on_click=lambda _e: palette_name.set("violet")),
                pf.Button("Emerald Neon", on_click=lambda _e: palette_name.set("emerald")),
                pf.Button("Sunset Amber", on_click=lambda _e: palette_name.set("amber")),
                pf.Button(
                    "Rotate +30",
                    on_click=lambda _e: rotation.set((rotation.value + 30) % 360),
                ),
                pf.Button(
                    "Toggle Shadow",
                    on_click=lambda _e: shadow_enabled.set(not shadow_enabled.peek()),
                ),
                pf.Button("Export SVG", variant="secondary", on_click=_export_svg),
            ),
            pf.Card(badge),
            pf.Text(
                lambda: (
                    f"Palette={palette_name.value} | Angle={rotation.value}deg | "
                    f"Shadow={shadow_enabled.value} | Node={scene_choice.value}"
                ),
                test_id="gallery-status",
            ),
        )
    )
