"""Phase H1 Reference Demo: Interactive Python-native Canvas Drawing App."""

from __future__ import annotations

from typing import Any

import pyfront as pf
from pyfront.graphics import Circle, LinearGradient, Polyline, Rect, Shadow, Text

app = pf.App(title="PyFront H1 Canvas Drawing Studio", debug=True)


@app.page("/")
def home() -> pf.VNode:
    active_tool = pf.state("pen")
    active_color = pf.state("#8B5CF6")
    strokes_count = pf.state(0)
    status = pf.state("Ready — click or drag inside the Canvas")
    drawing: dict[str, Any] = {"active": False, "pts": [], "preview": None}

    canvas = pf.Canvas(
        width=760,
        height=440,
        background="#0F172A",
        test_id="h1-drawing-canvas",
    )

    bg = canvas.layer("default")
    if bg is not None:
        bg.add(
            Rect(
                24,
                24,
                200,
                110,
                radius=14,
                fill=LinearGradient(24, 24, 224, 134, ((0.0, "#8B5CF6"), (1.0, "#22C55E"))),
                shadow=Shadow(color="rgba(0,0,0,0.45)", blur=14, offset_y=6),
                on_click=lambda _ev: status.set("Selected Gradient Card"),
            ),
            Text(
                "PyFront Canvas H1",
                42,
                84,
                font_size=20,
                font_weight="600",
                color="#FFFFFF",
                interactive=False,
            ),
        )

    draw_layer = canvas.add_layer("drawings", cache=True)

    def _on_down(ev: Any) -> None:
        if ev.target is not None:
            return
        tool = active_tool.value
        color = active_color.value
        if tool == "rect":
            draw_layer.add(Rect(ev.x - 35, ev.y - 25, 70, 50, radius=8, fill=color))
            strokes_count.set(strokes_count.value + 1)
            status.set(f"Added Rect at ({int(ev.x)}, {int(ev.y)})")
        elif tool == "circle":
            draw_layer.add(Circle(ev.x, ev.y, 28, fill=color))
            strokes_count.set(strokes_count.value + 1)
            status.set(f"Added Circle at ({int(ev.x)}, {int(ev.y)})")
        else:
            drawing["active"] = True
            drawing["pts"] = [(ev.x, ev.y)]
            preview = Polyline(drawing["pts"], stroke=color, stroke_width=3)
            drawing["preview"] = preview
            draw_layer.add(preview)

    def _on_move(ev: Any) -> None:
        if drawing["active"] and drawing["preview"] is not None:
            drawing["pts"].append((ev.x, ev.y))
            drawing["preview"].points = list(drawing["pts"])
            draw_layer.mark_dirty()

    def _on_up(_ev: Any) -> None:
        if drawing["active"]:
            drawing["active"] = False
            drawing["preview"] = None
            strokes_count.set(strokes_count.value + 1)
            status.set(f"Stroke #{strokes_count.value} committed in browser Python")

    canvas.on_pointer_down(_on_down)
    canvas.on_pointer_move(_on_move)
    canvas.on_pointer_up(_on_up)

    def _clear_drawings() -> None:
        draw_layer.clear()
        strokes_count.set(0)
        status.set("Canvas cleared")

    async def _export() -> None:
        await canvas.export_png("pyfront-h1-drawing.png")
        status.set("Exported pyfront-h1-drawing.png")

    return pf.Page(
        pf.Column(
            pf.Heading("PyFront H1 Canvas Drawing Studio", level=2),
            pf.Row(
                pf.Button("Pen", on_click=lambda: active_tool.set("pen")),
                pf.Button("Rect", on_click=lambda: active_tool.set("rect")),
                pf.Button("Circle", on_click=lambda: active_tool.set("circle")),
                pf.Button("Purple", on_click=lambda: active_color.set("#8B5CF6")),
                pf.Button("Emerald", on_click=lambda: active_color.set("#22C55E")),
                pf.Button("Amber", on_click=lambda: active_color.set("#F59E0B")),
                pf.Button("Clear", variant="secondary", on_click=_clear_drawings),
                pf.Button("Export PNG", variant="primary", on_click=_export),
                gap="sm",
                wrap=True,
            ),
            pf.Card(canvas, padding="sm"),
            pf.Text(
                lambda: (
                    f"Tool={active_tool.value} | Color={active_color.value} | "
                    f"Items={strokes_count.value} | {status.value}"
                ),
                muted=True,
            ),
        )
    )
