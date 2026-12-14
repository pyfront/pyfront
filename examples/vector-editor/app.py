"""Phase H3 Reference Application B: PyFront Vector Editor (SVG Workspace).

Demonstrates an interactive vector illustration/diagram editor powered by
EditorController, SelectionManager, LayerManager, HistoryManager, and pyfront.svg.
"""

from __future__ import annotations

from typing import Any

import pyfront as pf
from pyfront import graphics as gfx
from pyfront import svg as svg_mod

app = pf.App(title="PyFront H3 Vector Editor", debug=True)


@app.page("/")
def home() -> pf.VNode:
    fill_col = pf.state("#8B5CF6")
    stroke_col = pf.state("#F8FAFC")
    status = pf.state("Ready — select shapes, drag handles, or pick a creation tool")

    bg_rect = svg_mod.Rect(
        x=0, y=0, width=720, height=440, fill="#0B1120", id="ve-bg", locked=True
    )
    layer_base = svg_mod.SVGGroup(
        svg_mod.Rect(
            x=60,
            y=60,
            width=140,
            height=90,
            rx=12,
            fill="#8B5CF6",
            stroke="#F8FAFC",
            stroke_width=2,
            id="ve-rect-1",
        ),
        svg_mod.Circle(
            cx=310,
            cy=135,
            r=48,
            fill="#22C55E",
            stroke="#F8FAFC",
            stroke_width=2,
            id="ve-circle-1",
        ),
        name="Art Layer",
        attrs={"data-pf-layer": "Art Layer"},
        id="ve-layer-art",
    )
    layer_accent = svg_mod.SVGGroup(
        svg_mod.Ellipse(
            cx=500,
            cy=240,
            rx=82,
            ry=44,
            fill="#38BDF8",
            stroke="#F8FAFC",
            stroke_width=2,
            id="ve-ellipse-1",
        ),
        (
            svg_mod.Path(
                stroke="#F59E0B",
                stroke_width=4,
                fill="none",
                stroke_linecap="round",
                id="ve-path-1",
            )
            .move_to(120, 310)
            .bezier_to(220, 230, 320, 380, 440, 295)
        ),
        name="Overlay Graphics",
        attrs={"data-pf-layer": "Overlay Graphics"},
        id="ve-layer-overlay",
    )

    workspace = pf.SVG(
        bg_rect,
        layer_base,
        layer_accent,
        width=720,
        height=440,
        view_box="0 0 720 440",
        title="PyFront Vector Editor Workspace",
        description="Interactive vector editor built in browser-side Python",
        test_id="ve-svg",
    )

    editor = pf.EditorController(workspace, snap_guides=True)

    def _on_create(wx: float, wy: float, tool: str) -> Any:
        fc = fill_col.peek()
        sc = stroke_col.peek()
        target_layer = editor.layers.layers[0] if editor.layers.layers else workspace
        if tool == "rect":
            node: svg_mod.SVGNode = svg_mod.Rect(
                x=round(wx - 45, 1),
                y=round(wy - 30, 1),
                width=90,
                height=60,
                rx=8,
                fill=fc,
                stroke=sc,
                stroke_width=2,
            )
        elif tool == "circle":
            node = svg_mod.Circle(
                cx=round(wx, 1), cy=round(wy, 1), r=34, fill=fc, stroke=sc, stroke_width=2
            )
        elif tool == "ellipse":
            node = svg_mod.Ellipse(
                cx=round(wx, 1), cy=round(wy, 1), rx=55, ry=30, fill=fc, stroke=sc, stroke_width=2
            )
        elif tool == "line":
            node = svg_mod.Line(
                x1=round(wx - 40, 1),
                y1=round(wy - 20, 1),
                x2=round(wx + 40, 1),
                y2=round(wy + 20, 1),
                stroke=fc,
                stroke_width=3,
            )
        else:
            cx, cy = round(wx, 1), round(wy, 1)
            node = (
                svg_mod.Path(fill=fc, stroke=sc, stroke_width=2)
                .move_to(cx, cy - 35)
                .line_to(cx + 35, cy + 25)
                .line_to(cx - 35, cy + 25)
                .close()
            )
        editor.history.execute(
            gfx.CallbackCommand(
                f"Create {tool}",
                lambda lref=target_layer, n=node: lref.add(n),
                lambda lref=target_layer, n=node: lref.remove(n),
            )
        )
        editor.active_tool.set("select")
        status.set(f"Created {tool} ({node.id})")
        return node

    editor.on_create_shape = _on_create

    def _set_fill(col: str) -> None:
        fill_col.set(col)
        if editor.selection.selected_nodes:
            editor.apply_style({"fill": col}, merge_key="ve-fill")
            status.set(f"Updated fill={col}")

    def _set_stroke(col: str) -> None:
        stroke_col.set(col)
        if editor.selection.selected_nodes:
            editor.apply_style({"stroke": col}, merge_key="ve-stroke")
            status.set(f"Updated stroke={col}")

    def _add_layer() -> None:
        idx = len(editor.layers.layers) + 1
        editor.layers.create_layer(f"Layer {idx}")
        status.set(f"Created Layer {idx}")

    def _toggle_top_layer_visibility() -> None:
        layers = editor.layers.layers
        if not layers:
            return
        ly = layers[-1]
        cur_vis = ly.raw_attrs.get("visibility", "visible") != "hidden"
        editor.layers.set_visible(ly, not cur_vis)
        status.set(f"Layer '{ly.name}' visible={not cur_vis}")

    async def _export_svg(_ev: Any = None) -> None:
        await workspace.export_svg("vector-editor-export.svg")
        status.set("Exported vector-editor-export.svg")

    return pf.Page(
        pf.Column(
            pf.Heading("PyFront H3 Vector Editor"),
            pf.Row(
                pf.Button("Select", on_click=lambda _e: editor.active_tool.set("select")),
                pf.Button("Rect Tool", on_click=lambda _e: editor.active_tool.set("rect")),
                pf.Button("Circle Tool", on_click=lambda _e: editor.active_tool.set("circle")),
                pf.Button("Ellipse Tool", on_click=lambda _e: editor.active_tool.set("ellipse")),
                pf.Button("Line Tool", on_click=lambda _e: editor.active_tool.set("line")),
                pf.Button("Path Tool", on_click=lambda _e: editor.active_tool.set("path")),
                pf.Button("Fill Rose", on_click=lambda _e: _set_fill("#EC4899")),
                pf.Button("Fill Emerald", on_click=lambda _e: _set_fill("#22C55E")),
                pf.Button("Stroke Gold", on_click=lambda _e: _set_stroke("#F59E0B")),
                pf.Button("Delete", on_click=lambda _e: editor.delete_selected()),
                pf.Button("Undo", on_click=lambda _e: editor.history.undo()),
                pf.Button("Redo", on_click=lambda _e: editor.history.redo()),
                pf.Button("+ Layer", on_click=lambda _e: _add_layer()),
                pf.Button("Toggle Layer", on_click=lambda _e: _toggle_top_layer_visibility()),
                pf.Button("Zoom 1.25x", on_click=lambda _e: editor.set_zoom(1.25)),
                pf.Button("Zoom 1x", on_click=lambda _e: editor.set_zoom(1.0)),
                pf.Button("Export SVG", variant="secondary", on_click=_export_svg),
            ),
            pf.Card(workspace),
            pf.Text(
                lambda: (
                    f"Tool={editor.active_tool.value} | "
                    f"Sel={','.join(editor.selection.selected_ids.value) or 'none'} | "
                    f"Layers={len(editor.layers.layers)} (v{editor.layers.layers_version.value}) | "
                    f"Undo={editor.history.undo_count.value} "
                    f"Redo={editor.history.redo_count.value} | "
                    f"{status.value}"
                ),
                test_id="ve-status",
            ),
        )
    )
