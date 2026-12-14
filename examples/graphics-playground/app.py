"""Phase H3 Reference Application A: PyFront Interactive 2D Graphics Playground.

Demonstrates Canvas + SVG surfaces powered by reusable H3 framework primitives:
EditorController, SelectionManager, LayerManager, HistoryManager, and pf.animate.
"""

from __future__ import annotations

from typing import Any

import pyfront as pf
from pyfront import graphics as gfx
from pyfront import svg as svg_mod

app = pf.App(title="PyFront H3 Graphics Playground", debug=True)


@app.page("/")
def home() -> pf.VNode:
    active_surface = pf.state("canvas")
    active_color = pf.state("#8B5CF6")
    snap_enabled = pf.state(False)
    status = pf.state("Click, Shift+click, marquee drag, or resize/rotate any selected shape")

    canvas = pf.Canvas(
        gfx.Rect(
            40,
            40,
            120,
            80,
            radius=10,
            fill="#8B5CF6",
            stroke="#F8FAFC",
            stroke_width=2,
            id="pg-c-rect",
        ),
        gfx.Circle(240, 95, 42, fill="#22C55E", stroke="#FFFFFF", stroke_width=2, id="pg-c-circle"),
        gfx.Ellipse(
            140, 210, 68, 34, fill="#38BDF8", stroke="#FFFFFF", stroke_width=2, id="pg-c-ellipse"
        ),
        width=460,
        height=320,
        background="#0F172A",
        test_id="pg-canvas",
    )
    canvas_ed = pf.EditorController(canvas, snap_guides=True)

    # --- Surface 2: Interactive SVG ---
    svg_scene = pf.SVG(
        svg_mod.Rect(x=0, y=0, width=460, height=320, fill="#0F172A", id="pg-s-bg", locked=True),
        svg_mod.Rect(
            x=40,
            y=40,
            width=120,
            height=80,
            rx=10,
            fill="#8B5CF6",
            stroke="#F8FAFC",
            stroke_width=2,
            id="pg-s-rect",
        ),
        svg_mod.Circle(
            cx=240, cy=95, r=42, fill="#22C55E", stroke="#FFFFFF", stroke_width=2, id="pg-s-circle"
        ),
        svg_mod.Ellipse(
            cx=140,
            cy=210,
            rx=68,
            ry=34,
            fill="#38BDF8",
            stroke="#FFFFFF",
            stroke_width=2,
            id="pg-s-ellipse",
        ),
        width=460,
        height=320,
        view_box="0 0 460 320",
        title="PyFront Playground SVG",
        test_id="pg-svg",
    )
    svg_ed = pf.EditorController(svg_scene, snap_guides=True)

    def _create_on_canvas(wx: float, wy: float, tool: str) -> Any:
        col = active_color.peek()
        if tool == "rect":
            node: Any = gfx.Rect(
                wx - 40, wy - 25, 80, 50, radius=8, fill=col, stroke="#FFF", stroke_width=2
            )
        elif tool == "circle":
            node = gfx.Circle(wx, wy, 32, fill=col, stroke="#FFF", stroke_width=2)
        else:
            node = gfx.Ellipse(wx, wy, 48, 28, fill=col, stroke="#FFF", stroke_width=2)
        ly = canvas.layers[0]
        canvas_ed.history.execute(
            gfx.CallbackCommand(
                f"Add {tool}", lambda n=node: ly.add(n), lambda n=node: ly.remove(n)
            )
        )
        canvas_ed.active_tool.set("select")
        return node

    def _create_on_svg(wx: float, wy: float, tool: str) -> Any:
        col = active_color.peek()
        if tool == "rect":
            node: Any = svg_mod.Rect(
                x=round(wx - 40, 1),
                y=round(wy - 25, 1),
                width=80,
                height=50,
                rx=8,
                fill=col,
                stroke="#FFF",
                stroke_width=2,
            )
        elif tool == "circle":
            node = svg_mod.Circle(
                cx=round(wx, 1), cy=round(wy, 1), r=32, fill=col, stroke="#FFF", stroke_width=2
            )
        else:
            node = svg_mod.Ellipse(
                cx=round(wx, 1),
                cy=round(wy, 1),
                rx=48,
                ry=28,
                fill=col,
                stroke="#FFF",
                stroke_width=2,
            )
        svg_ed.history.execute(
            gfx.CallbackCommand(
                f"Add {tool}",
                lambda n=node: svg_scene.add(n),
                lambda n=node: svg_scene.remove(n),
            )
        )
        svg_ed.active_tool.set("select")
        return node

    canvas_ed.on_create_shape = _create_on_canvas
    svg_ed.on_create_shape = _create_on_svg

    def _cur() -> pf.EditorController:
        return canvas_ed if active_surface.peek() == "canvas" else svg_ed

    def _set_tool(tool: str) -> None:
        canvas_ed.active_tool.set(tool)
        svg_ed.active_tool.set(tool)
        status.set(f"Tool={tool}")

    def _toggle_snap() -> None:
        nxt = not snap_enabled.peek()
        snap_enabled.set(nxt)
        grid_val = 20.0 if nxt else 0.0
        canvas_ed.snap_grid = grid_val
        svg_ed.snap_grid = grid_val
        status.set(f"Grid Snap={'20px' if nxt else 'Off'}")

    def _apply_color(hex_col: str) -> None:
        active_color.set(hex_col)
        ed = _cur()
        if ed.selection.selected_nodes:
            ed.apply_style({"fill": hex_col}, merge_key="color")
            status.set(f"Applied fill {hex_col}")

    def _animate_selected() -> None:
        ed = _cur()
        nodes = ed.selection.selected_nodes
        if not nodes:
            target = (
                canvas.find_node("pg-c-rect")
                if active_surface.peek() == "canvas"
                else svg_scene.find_node("pg-s-rect")
            )
        else:
            target = nodes[0]
        if target is None:
            return
        pf.animate(
            target,
            duration=0.35,
            rotation=45,
            opacity=0.75,
            easing="ease_out",
            on_complete=lambda _a: status.set("Animation complete"),
        ).play()
        status.set(f"Playing animation on {target.id}")

    async def _export_active(_ev: Any = None) -> None:
        if active_surface.peek() == "canvas":
            await canvas.export_png("playground-canvas.png")
            status.set("Exported playground-canvas.png")
        else:
            await svg_scene.export_svg("playground-svg.svg")
            status.set("Exported playground-svg.svg")

    return pf.Page(
        pf.Column(
            pf.Heading("PyFront H3 2D Graphics Playground"),
            pf.Row(
                pf.Button(
                    "Focus Canvas",
                    test_id="btn-focus-canvas",
                    on_click=lambda _e: active_surface.set("canvas"),
                ),
                pf.Button(
                    "Focus SVG",
                    test_id="btn-focus-svg",
                    on_click=lambda _e: active_surface.set("svg"),
                ),
                pf.Button("Select", on_click=lambda _e: _set_tool("select")),
                pf.Button("Rect", on_click=lambda _e: _set_tool("rect")),
                pf.Button("Circle", on_click=lambda _e: _set_tool("circle")),
                pf.Button("Ellipse", on_click=lambda _e: _set_tool("ellipse")),
                pf.Button("Rose #EC4899", on_click=lambda _e: _apply_color("#EC4899")),
                pf.Button("Amber #F59E0B", on_click=lambda _e: _apply_color("#F59E0B")),
                pf.Button("Toggle Grid", on_click=lambda _e: _toggle_snap()),
                pf.Button(
                    "Group",
                    on_click=lambda _e: (
                        (grp := _cur().layers.group(_cur().selection.selected_nodes))
                        and _cur().selection.select(grp)
                    ),
                ),
                pf.Button(
                    "Front",
                    on_click=lambda _e: [
                        _cur().layers.move_to_front(n) for n in _cur().selection.selected_nodes
                    ],
                ),
                pf.Button("Undo", on_click=lambda _e: _cur().history.undo()),
                pf.Button("Redo", on_click=lambda _e: _cur().history.redo()),
                pf.Button("Zoom 1.25x", on_click=lambda _e: _cur().set_zoom(1.25)),
                pf.Button("Zoom 1x", on_click=lambda _e: _cur().set_zoom(1.0)),
                pf.Button("Animate Selected", on_click=lambda _e: _animate_selected()),
                pf.Button("Export", variant="secondary", on_click=_export_active),
            ),
            pf.Row(
                pf.Card(pf.Column(pf.Text("Canvas Surface (Spatial + Layer Cache)"), canvas)),
                pf.Card(pf.Column(pf.Text("SVG Surface (Native DOM + Surgical)"), svg_scene)),
            ),
            pf.Text(
                lambda: (
                    f"Active={active_surface.value} | "
                    f"CanvasSel={len(canvas_ed.selection.selected_ids.value)} | "
                    f"SVGSel={len(svg_ed.selection.selected_ids.value)} | "
                    f"Undo={_cur().history.undo_count.value} "
                    f"Redo={_cur().history.redo_count.value} | "
                    f"{status.value}"
                ),
                test_id="pg-status",
            ),
        )
    )
