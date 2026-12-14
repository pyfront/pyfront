"""Phase H2 Reference Application A: Interactive Python-Native SVG Design Studio."""

from __future__ import annotations

from typing import Any

import pyfront as pf
from pyfront.svg import (
    SVG,
    Circle,
    Ellipse,
    Filter,
    Line,
    LinearGradient,
    Path,
    Pattern,
    Rect,
    SVGDefs,
    SVGEvent,
    SVGGroup,
    SVGTransform,
    Text,
)

app = pf.App(title="PyFront H2 SVG Design Studio", debug=True)


@app.page("/")
def home() -> pf.VNode:
    active_tool = pf.state("select")
    active_color = pf.state("#8B5CF6")
    hero_angle = pf.state(0)
    hero_scale = pf.state(1.0)
    selected_label = pf.state("None")
    shape_count = pf.state(0)
    status = pf.state("Click a shape or pick a tool and click inside the SVG stage")

    grid_pat = Pattern(
        Path(stroke="rgba(148,163,184,0.14)", stroke_width=1, fill="none")
        .move_to(24, 0)
        .line_to(0, 0)
        .line_to(0, 24),
        width=24,
        height=24,
        id="studio-grid-pat",
    )
    hero_grad = LinearGradient(
        stops=[(0.0, "#8B5CF6"), (0.55, "#EC4899"), (1.0, "#22C55E")],
        id="studio-hero-grad",
    )
    soft_shadow = Filter(drop_shadow=(0, 6, 10, "rgba(0,0,0,0.45)"), id="studio-shadow")

    hero_tx = pf.computed(
        lambda: SVGTransform()
        .translate(160, 120)
        .rotate(hero_angle.value)
        .scale(hero_scale.value)
    )

    user_layer = SVGGroup(id="studio-user-layer")
    created_nodes: list[Any] = []

    hero_group = SVGGroup(
        Rect(
            x=-70,
            y=-45,
            width=140,
            height=90,
            rx=14,
            fill=hero_grad,
            filter=soft_shadow,
            cursor="pointer",
            id="hero-card",
            on_click=lambda ev: (
                ev.stop_propagation(),
                selected_label.set("Gradient Hero Card"),
                status.set("Selected Gradient Hero Card"),
            ),
        ),
        Circle(
            cx=0,
            cy=0,
            r=24,
            fill=active_color,
            stroke="#FFFFFF",
            stroke_width=2.5,
            cursor="pointer",
            id="hero-orb",
            on_click=lambda ev: (
                ev.stop_propagation(),
                selected_label.set("Interactive Accent Orb"),
                status.set("Selected Interactive Accent Orb (reactive fill)"),
            ),
        ),
        transform=hero_tx,
        id="studio-hero-group",
    )

    curve = (
        Path(
            stroke="#38BDF8",
            stroke_width=3.5,
            fill="none",
            stroke_linecap="round",
            id="studio-bezier",
            cursor="pointer",
            on_click=lambda ev: (
                ev.stop_propagation(),
                selected_label.set("Cubic Bezier Ribbon"),
                status.set("Selected Cubic Bezier Ribbon"),
            ),
        )
        .move_to(320, 80)
        .bezier_to(400, 20, 480, 180, 560, 95)
        .smooth_bezier_to(660, 175, 700, 95)
    )

    sample_ellipse = Ellipse(
        cx=470,
        cy=280,
        rx=75,
        ry=38,
        fill="rgba(56,189,248,0.22)",
        stroke="#38BDF8",
        stroke_width=2.5,
        cursor="pointer",
        id="studio-ellipse",
        on_click=lambda ev: (
            ev.stop_propagation(),
            selected_label.set("Vector Ellipse"),
            status.set("Selected Vector Ellipse"),
        ),
    )

    guide_line = Line(
        x1=320,
        y1=210,
        x2=690,
        y2=210,
        stroke="#64748B",
        stroke_width=1.5,
        stroke_dasharray="6 4",
        id="studio-guide-line",
    )

    def _on_stage_click(ev: SVGEvent) -> None:
        tool = active_tool.peek()
        if tool == "select":
            selected_label.set("Stage Background")
            status.set(f"Stage click at SVG ({ev.svg_x:.1f}, {ev.svg_y:.1f})")
            return

        color = active_color.peek()
        idx = len(created_nodes) + 1
        node_id = f"user-shape-{idx}"
        label = f"{tool.title()} #{idx}"

        def _pick(e: SVGEvent, name: str = label) -> None:
            e.stop_propagation()
            selected_label.set(name)
            status.set(f"Selected {name}")

        if tool == "rect":
            node = Rect(
                x=round(ev.svg_x - 36, 1),
                y=round(ev.svg_y - 24, 1),
                width=72,
                height=48,
                rx=8,
                fill=color,
                stroke="#F8FAFC",
                stroke_width=2,
                cursor="pointer",
                id=node_id,
                on_click=_pick,
            )
        elif tool == "circle":
            node = Circle(
                cx=round(ev.svg_x, 1),
                cy=round(ev.svg_y, 1),
                r=28,
                fill=color,
                stroke="#F8FAFC",
                stroke_width=2,
                cursor="pointer",
                id=node_id,
                on_click=_pick,
            )
        else:
            cx, cy = round(ev.svg_x, 1), round(ev.svg_y, 1)
            node = (
                Path(
                    fill=color,
                    stroke="#F8FAFC",
                    stroke_width=2,
                    cursor="pointer",
                    id=node_id,
                    on_click=_pick,
                )
                .move_to(cx, cy - 28)
                .line_to(cx + 26, cy + 20)
                .line_to(cx - 26, cy + 20)
                .close()
            )
        created_nodes.append(node)
        user_layer.add(node)
        shape_count.set(len(created_nodes))
        selected_label.set(label)
        status.set(f"Placed {label} at ({ev.svg_x:.0f}, {ev.svg_y:.0f})")

    stage = SVG(
        SVGDefs(grid_pat, hero_grad, soft_shadow),
        Rect(x=0, y=0, width=760, height=400, fill="#0F172A", id="studio-bg"),
        Rect(x=0, y=0, width=760, height=400, fill=grid_pat, id="studio-grid"),
        guide_line,
        hero_group,
        curve,
        sample_ellipse,
        user_layer,
        Text(
            lambda: f"Selected: {selected_label.value}",
            x=24,
            y=372,
            font_size=15,
            fill="#CBD5E1",
            id="studio-hud-text",
        ),
        width=760,
        height=400,
        view_box="0 0 760 400",
        title="PyFront SVG Design Studio",
        description="Interactive browser-native SVG composition scene",
        aria_label="SVG Design Studio Stage",
        test_id="h2-svg-studio",
        id="h2-svg-root",
        on_click=_on_stage_click,
    )

    def _clear_added(_ev: Any = None) -> None:
        created_nodes.clear()
        user_layer.clear()
        shape_count.set(0)
        selected_label.set("None")
        status.set("Cleared user shapes")

    async def _export_svg(_ev: Any = None) -> None:
        await stage.export_svg("pyfront-design-studio.svg")
        status.set("Downloaded pyfront-design-studio.svg")

    async def _export_png(_ev: Any = None) -> None:
        await stage.export_png("pyfront-design-studio.png")
        status.set("Downloaded pyfront-design-studio.png")

    return pf.Page(
        pf.Column(
            pf.Heading("PyFront H2 SVG Design Studio"),
            pf.Text(
                "100% browser-side Python (Pyodide Worker) + native SVG DOM patching.",
            ),
            pf.Row(
                pf.Button("Select", on_click=lambda _e: active_tool.set("select")),
                pf.Button("Rect Tool", on_click=lambda _e: active_tool.set("rect")),
                pf.Button("Circle Tool", on_click=lambda _e: active_tool.set("circle")),
                pf.Button("Triangle Tool", on_click=lambda _e: active_tool.set("triangle")),
                pf.Button("Violet", on_click=lambda _e: active_color.set("#8B5CF6")),
                pf.Button("Emerald", on_click=lambda _e: active_color.set("#22C55E")),
                pf.Button("Rose", on_click=lambda _e: active_color.set("#EC4899")),
                pf.Button("Rotate +15", on_click=lambda _e: hero_angle.set(hero_angle.value + 15)),
                pf.Button(
                    "Zoom Hero",
                    on_click=lambda _e: hero_scale.set(1.2 if hero_scale.value == 1.0 else 1.0),
                ),
                pf.Button("Clear Added", variant="secondary", on_click=_clear_added),
                pf.Button("Export SVG", variant="secondary", on_click=_export_svg),
                pf.Button("Export PNG", variant="secondary", on_click=_export_png),
            ),
            pf.Card(stage),
            pf.Text(
                lambda: (
                    f"Tool={active_tool.value} | Color={active_color.value} | "
                    f"Added={shape_count.value} | {status.value}"
                ),
                test_id="studio-status",
            ),
        )
    )
