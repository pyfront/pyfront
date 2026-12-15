"""Phase H3 Python unit & subsystem tests: transforms, selection, layers, history, animation."""

from __future__ import annotations

from typing import Any

import pytest

import pyfront as pf
from pyfront import graphics as gfx
from pyfront import svg as svg_mod
from pyfront.browser_runtime.client.gfx_core import (
    BBox,
    GraphicsEvent,
    Matrix2D,
    ViewportTransform,
)
from pyfront.browser_runtime.client.gfx_history import CallbackCommand, GeometryCommand
from pyfront.browser_runtime.client.gfx_interaction import SVGAdapter


def test_matrix2d_bbox_and_coordinate_transforms() -> None:
    m = Matrix2D.translate(100, 50).multiply(Matrix2D.rotate(90)).multiply(Matrix2D.scale(2, 1))
    wx, wy = m.apply_point(10, 0)
    assert abs(wx - 100.0) < 1e-6
    assert abs(wy - 70.0) < 1e-6
    lx, ly = m.invert_point(wx, wy)
    assert abs(lx - 10.0) < 1e-6
    assert abs(ly - 0.0) < 1e-6

    with pytest.raises(ZeroDivisionError):
        Matrix2D(1, 0, 1, 0, 0, 0).inverse()

    b1 = BBox(10, 20, 40, 30)
    b2 = BBox(35, 35, 25, 25)
    assert b1.intersects(b2)
    assert not b1.contains_box(b2)
    assert BBox(0, 0, 100, 100).contains_box(b1)
    u = BBox.union_all([b1, b2])
    assert u == BBox(10, 20, 50, 40)

    vp = ViewportTransform(zoom=1.0, pan_x=0.0, pan_y=0.0)
    vp.zoom_at(2.0, 200.0, 100.0)
    sx, sy = vp.world_to_surface(200.0, 100.0)
    assert abs(sx - 200.0) < 1e-6 and abs(sy - 100.0) < 1e-6
    rwx, rwy = vp.surface_to_world(240.0, 140.0)
    assert abs(rwx - 220.0) < 1e-6 and abs(rwy - 120.0) < 1e-6


def test_selection_hit_testing_layers_and_parent_child_transforms() -> None:
    r1 = gfx.Rect(20, 20, 80, 60, fill="#8B5CF6", id="r1")
    c_locked = gfx.Circle(50, 50, 20, fill="#EF4444", locked=True, id="c_lock")
    r_hidden = gfx.Rect(150, 20, 60, 60, visible=False, id="r_hide")
    grp_child = gfx.Rect(10, 10, 30, 30, fill="#22C55E", id="gc")
    grp = gfx.Group(grp_child, tx=200, ty=100, rotation=90, id="grp")
    canvas = gfx.Canvas(r1, c_locked, r_hidden, grp, width=600, height=400)

    assert grp_child.parent is grp
    # Nested group world matrix maps child (10,10) rotated +90 deg at (200,100) -> (190,110)
    gw = grp_child.world_bounds()
    assert abs(gw[0] - 160.0) < 1e-6 and abs(gw[1] - 110.0) < 1e-6

    ed = pf.EditorController(canvas)
    # Locked circle must NOT be selected when clicked directly; underlying r1 is selected
    ed.handle_pointer_down(gfx.CanvasPointerEvent("pointerdown", 50, 50))
    ed.handle_pointer_up(gfx.CanvasPointerEvent("pointerup", 50, 50))
    assert ed.selection.selected_ids.peek() == ("r1",)

    # Select all excludes locked & hidden items
    selected = ed.selection.select_all()
    sel_ids = {n.id for n in selected}
    assert sel_ids == {"r1", "grp"}

    # Marquee intersection vs containment
    ed.selection.select_in_rect(BBox(0, 0, 120, 120), mode="contain")
    assert ed.selection.selected_ids.peek() == ("r1",)

    # Layer operations (create, rename, move_to_layer, visibility, lock, reorder, remove)
    fg = ed.layers.create_layer("Foreground")
    assert ed.layers.rename_layer(fg, "FG-Top")
    assert ed.layers.move_to_layer(r1, fg)
    ed.layers.set_locked(fg, True)
    ed.selection.clear()
    ed.selection.select(r1)  # excluded while layer is locked
    assert ed.selection.selected_ids.peek() == ()
    ed.layers.set_locked(fg, False)
    ed.layers.set_visible(fg, False)
    assert not ed.adapter.is_visible(r1)
    ed.dispose()


def test_drag_resize_rotate_escape_cancel_and_history_transactions_canvas_and_svg() -> None:
    # 1. Canvas workflow
    c_rect = gfx.Rect(50, 50, 100, 80, fill="#8B5CF6", id="cr")
    c_circ = gfx.Circle(260, 90, 30, fill="#22C55E", id="cc")
    canvas = gfx.Canvas(c_rect, c_circ, width=600, height=400)
    ced = pf.EditorController(canvas, snap_grid=10.0)

    # Single click selects + single drag gesture becomes 1 history entry
    ced.handle_pointer_down(gfx.CanvasPointerEvent("pointerdown", 80, 80))
    ced.handle_pointer_move(gfx.CanvasPointerEvent("pointermove", 104, 114))
    ced.handle_pointer_up(gfx.CanvasPointerEvent("pointerup", 104, 114))
    assert c_rect.x == 70.0 and c_rect.y == 80.0  # snapped to 10px grid
    assert ced.history.undo_count.peek() == 1

    # Escape cancels an active drag cleanly with 0 extra history push
    ced.handle_pointer_down(gfx.CanvasPointerEvent("pointerdown", 90, 100))
    ced.handle_pointer_move(gfx.CanvasPointerEvent("pointermove", 200, 200))
    ced.handle_key_down(gfx.CanvasKeyEvent("keydown", "Escape"))
    assert c_rect.x == 70.0 and c_rect.y == 80.0
    assert ced.history.undo_count.peek() == 1

    # Corner resize SE handle on c_rect (box is 70,80 -> 170,160)
    ced.handle_pointer_down(gfx.CanvasPointerEvent("pointerdown", 170, 160))
    ced.handle_pointer_move(gfx.CanvasPointerEvent("pointermove", 210, 200))
    ced.handle_pointer_up(gfx.CanvasPointerEvent("pointerup", 210, 200))
    assert c_rect.width == 140.0 and c_rect.height == 120.0
    assert ced.history.undo_count.peek() == 2

    # Undo -> Redo
    assert ced.history.undo()
    assert c_rect.width == 100.0 and c_rect.height == 80.0
    assert ced.history.redo()
    assert c_rect.width == 140.0 and c_rect.height == 120.0

    # Group & Ungroup via Ctrl+G / Ctrl+Shift+G
    ced.selection.select(c_rect, c_circ)
    ced.handle_key_down(gfx.CanvasKeyEvent("keydown", "g", ctrl_key=True))
    assert len(ced.selection.selected_nodes) == 1
    assert isinstance(ced.selection.selected_nodes[0], gfx.Group)
    ced.handle_key_down(gfx.CanvasKeyEvent("keydown", "g", ctrl_key=True, shift_key=True))
    assert len(ced.selection.selected_nodes) == 2

    # 2. SVG workflow
    s_rect = svg_mod.Rect(x=40, y=40, width=100, height=60, fill="#8B5CF6", id="sr")
    s_grp = svg_mod.SVGGroup(
        svg_mod.Circle(cx=20, cy=20, r=15, fill="#22C55E", id="sc"),
        transform="translate(200, 100)",
        id="sgrp",
    )
    svg_doc = svg_mod.SVG(s_rect, s_grp, width=600, height=400)
    sed = pf.EditorController(svg_doc)

    # Rotate handle on s_rect
    sed.selection.select(s_rect)
    sb = sed.selection.selection_bounds()
    assert sb is not None
    sed.handle_pointer_down(
        svg_mod.SVGEvent(
            "pointerdown", s_rect.id, svg_x=sb.cx, svg_y=sb.y - 24, handle="rotate"
        )
    )
    sed.handle_pointer_move(
        svg_mod.SVGEvent(
            "pointermove", s_rect.id, svg_x=sb.cx + 24, svg_y=sb.cy, shift_key=True
        )
    )
    sed.handle_pointer_up(svg_mod.SVGEvent("pointerup", s_rect.id, svg_x=sb.cx + 24, svg_y=sb.cy))
    assert "rotate(" in str(s_rect.raw_attrs.get("transform", ""))
    assert sed.history.undo_count.peek() == 1
    assert sed.history.undo()
    assert s_rect.raw_attrs.get("transform") is None

    # Style command consecutive merge + transaction grouping
    sed.selection.select(s_rect)
    sed.apply_style({"fill": "#111111"}, merge_key="color")
    sed.apply_style({"fill": "#222222"}, merge_key="color")
    assert s_rect.raw_attrs["fill"] == "#222222"
    assert sed.history.undo_count.peek() == 1  # merged cleanly into 1 history entry
    assert sed.history.undo()
    assert s_rect.raw_attrs["fill"] == "#8B5CF6"

    with sed.history.transaction("Multi-Step"):
        sed.apply_style({"fill": "#AAAAAA"})
        before = {"sr": sed.adapter.snapshot_geometry(s_rect)}
        sed.adapter.translate_by(s_rect, 25, 15)
        after = {"sr": sed.adapter.snapshot_geometry(s_rect)}
        sed.history.record(GeometryCommand(sed.adapter, before, after))
    assert sed.history.undo_count.peek() == 1
    assert sed.history.undo()
    assert s_rect.raw_attrs["fill"] == "#8B5CF6" and s_rect.raw_attrs["x"] == 40
    assert sed.history.redo()
    assert s_rect.raw_attrs["fill"] == "#AAAAAA" and s_rect.raw_attrs["x"] == 65
    ced.dispose()
    sed.dispose()


def test_history_limit_and_animation_interpolation() -> None:
    hist = pf.HistoryManager(max_entries=5)
    counter = [0]
    for i in range(10):
        hist.execute(
            CallbackCommand(
                f"op-{i}",
                lambda: counter.__setitem__(0, counter[0] + 1),
                lambda: counter.__setitem__(0, counter[0] - 1),
            )
        )
    assert counter[0] == 10
    assert hist.undo_count.peek() == 5
    while hist.undo():
        pass
    assert counter[0] == 5

    node = gfx.Rect(0, 0, 50, 50, rotation=0.0, opacity=1.0, fill="#000000")
    anim = pf.animate(
        node,
        duration=1.0,
        delay=0.2,
        x=100.0,
        rotation=90.0,
        opacity=0.0,
        fill="#ffffff",
        easing="linear",
        repeat=2,
        alternate=True,
    )
    assert anim.status.peek() == "idle"
    assert anim.interpolate_at(0.1)["x"] == 0.0
    mid = anim.interpolate_at(0.7)  # 0.5 through 1.0s duration
    assert abs(mid["x"] - 50.0) < 1e-6
    assert abs(mid["rotation"] - 45.0) < 1e-6
    assert abs(mid["opacity"] - 0.5) < 1e-6
    assert mid["fill"].lower() in ("#808080", "#7f7f7f")
    # Second repeat cycle runs backwards due to alternate=True
    rev = anim.interpolate_at(1.7)
    assert abs(rev["x"] - 50.0) < 1e-6
    # 2 cycles * 1.0 + 0.2 delay = 2.2s -> ends at 0 when alternate & even repeats
    end_vals = anim.interpolate_at(2.5)
    assert abs(end_vals["x"] - 0.0) < 1e-6

    anim.play()
    assert anim.status.peek() == "running"
    anim.pause()
    assert anim.status.peek() == "paused"
    anim.resume()
    assert anim.status.peek() == "running"
    anim.cancel()
    assert anim.status.peek() == "cancelled"

    ev = GraphicsEvent("pointerdown", target_id="r1")
    assert not ev.propagation_stopped
    ev.stop_propagation()
    assert ev.propagation_stopped


def test_svg_spatial_index_invalidation_and_query_accuracy() -> None:
    nodes = [
        svg_mod.Rect(
            x=(i % 20) * 35,
            y=(i // 20) * 35,
            width=24,
            height=24,
            fill="#8B5CF6",
            id=f"sp-{i}",
        )
        for i in range(120)
    ]
    shifted = svg_mod.Rect(x=5, y=5, width=30, height=30, fill="#22C55E", id="sp-shifted")
    layer2 = svg_mod.SVGGroup(
        shifted,
        transform="translate(500, 300)",
        attrs={"data-pf-layer": "Layer 2"},
        id="sp-layer-2",
    )
    doc = svg_mod.SVG(*nodes, layer2, width=900, height=600)
    ed = pf.EditorController(doc)

    # Spatial index activates at >= 64 nodes
    assert isinstance(ed.adapter, SVGAdapter)
    assert ed.adapter.hit_test(10, 10) is nodes[0]
    assert len(ed.adapter._spatial_cells) > 0

    # Transformed layer ancestor hit testing works accurately via parent_mat
    assert ed.adapter.hit_test(515, 315) is shifted

    # Moving a node invalidates _scene_version and updates spatial cell lookup
    nodes[0].set_attrs({"x": 760, "y": 420})
    assert ed.adapter.hit_test(10, 10) is None
    assert ed.adapter.hit_test(770, 430) is nodes[0]

    # Locking excludes without stale index hits
    ed.adapter.set_locked(nodes[0], True)
    assert ed.adapter.hit_test(770, 430) is None
    ed.adapter.set_locked(nodes[0], False)

    # Hiding via visibility invalidates spatial index
    nodes[0].set_attr("visibility", "hidden")
    assert ed.adapter.hit_test(770, 430) is None

    # Marquee spatial cell query
    hits = ed.adapter.query_rect(BBox(0, 0, 80, 80), mode="intersect")
    assert all(isinstance(h, svg_mod.SVGNode) for h in hits)
    assert any(h.id == "sp-1" for h in hits)
    ed.dispose()


def test_svg_overlay_surgical_reconciliation_and_handle_identity() -> None:
    rect = svg_mod.Rect(x=40, y=40, width=120, height=80, fill="#8B5CF6", id="s-rect")
    guide_target = svg_mod.Rect(x=300, y=200, width=40, height=40, fill="#22C55E", id="s-other")
    doc = svg_mod.SVG(rect, guide_target, width=460, height=320, view_box="0 0 460 320")
    doc.to_dict()  # Simulate initial mount subtree registration before attaching patches
    emitted: list[dict[str, Any]] = []
    doc._mounted_root_id = doc.id
    doc._emit_patch_cb = emitted.append

    ed = pf.EditorController(doc, snap_guides=True)
    assert isinstance(ed.adapter, SVGAdapter)
    emitted.clear()

    # 1. Initial pointerdown inserts the overlay group and 11 handle/outline nodes exactly once
    ed.handle_pointer_down(svg_mod.SVGEvent("pointerdown", target_id=doc.id, svg_x=70, svg_y=70))
    ov = doc.find_node("__pf_editor_overlay__")
    assert isinstance(ov, svg_mod.SVGGroup)
    se_node = next(
        ch for ch in ov.children if ch.raw_attrs.get("data-pf-handle") == "se"
    )
    se_id = se_node.id
    se_inserts = [
        op
        for op in emitted
        if op["op"] == "svg_insert"
        and op["node"].get("attrs", {}).get("data-pf-handle") == "se"
    ]
    se_removes = [op for op in emitted if op["op"] == "svg_remove" and op["target_id"] == se_id]
    assert len(se_inserts) == 1
    assert se_removes == []

    # 2. Dragging across multiple pointermove events updates SE handle attrs in place (0 churn)
    emitted.clear()
    ed.handle_pointer_move(svg_mod.SVGEvent("pointermove", target_id=doc.id, svg_x=90, svg_y=85))
    ed.handle_pointer_move(svg_mod.SVGEvent("pointermove", target_id=doc.id, svg_x=110, svg_y=95))
    assert not [op for op in emitted if op["op"] in ("svg_insert", "svg_remove")]
    se_attr_updates = [
        op for op in emitted if op["op"] == "svg_set_attr" and op["target_id"] == se_id
    ]
    assert any(op["attr"] == "x" and float(op["value"]) > 190 for op in se_attr_updates)
    assert next(ch for ch in ov.children if ch.raw_attrs.get("data-pf-handle") == "se") is se_node

    # 3. Completing drag (pointerup + history record) preserves SE node identity
    # without emitting overlay insert/remove churn
    emitted.clear()
    ed.handle_pointer_up(svg_mod.SVGEvent("pointerup", target_id=doc.id, svg_x=110, svg_y=95))
    assert next(ch for ch in ov.children if ch.raw_attrs.get("data-pf-handle") == "se") is se_node
    assert emitted == []

    # 4. Repeating refresh_overlay with identical state emits 0 patch ops
    ed.refresh_overlay()
    assert emitted == []

    # 5. Resize from SE handle keeps handle identity & updates rectangle dimensions cleanly
    se_x = float(se_node.raw_attrs["x"]) + float(se_node.raw_attrs["width"]) * 0.5
    se_y = float(se_node.raw_attrs["y"]) + float(se_node.raw_attrs["height"]) * 0.5
    emitted.clear()
    ed.handle_pointer_down(
        svg_mod.SVGEvent("pointerdown", target_id=se_id, handle="se", svg_x=se_x, svg_y=se_y)
    )
    ed.handle_pointer_move(
        svg_mod.SVGEvent(
            "pointermove", target_id=doc.id, handle="se", svg_x=se_x + 35, svg_y=se_y + 20
        )
    )
    ed.handle_pointer_up(
        svg_mod.SVGEvent(
            "pointerup", target_id=doc.id, handle="se", svg_x=se_x + 35, svg_y=se_y + 20
        )
    )
    assert float(rect.raw_attrs["width"]) > 140
    assert next(ch for ch in ov.children if ch.raw_attrs.get("data-pf-handle") == "se") is se_node
    assert not [op for op in emitted if op["op"] in ("svg_insert", "svg_remove")]

    # 6. Snap guides appear when aligned to guide_target center and remove cleanly on release
    emitted.clear()
    ed.handle_pointer_down(
        svg_mod.SVGEvent(
            "pointerdown",
            target_id=rect.id,
            svg_x=float(rect.raw_attrs["x"]) + 10,
            svg_y=float(rect.raw_attrs["y"]) + 10,
        )
    )
    cur_box = rect.world_bounds()
    dx_align = guide_target.world_bounds().cx - cur_box.cx
    ed.handle_pointer_move(
        svg_mod.SVGEvent(
            "pointermove",
            target_id=doc.id,
            svg_x=float(rect.raw_attrs["x"]) + 10 + dx_align,
            svg_y=float(rect.raw_attrs["y"]) + 10,
        )
    )
    assert len(ed.adapter._overlay_guides) == 1
    ed.handle_pointer_up(
        svg_mod.SVGEvent(
            "pointerup",
            target_id=doc.id,
            svg_x=float(rect.raw_attrs["x"]) + 10 + dx_align,
            svg_y=float(rect.raw_attrs["y"]) + 10,
        )
    )
    assert ed.adapter._overlay_guides == []
    assert next(ch for ch in ov.children if ch.raw_attrs.get("data-pf-handle") == "se") is se_node

    # 7. Marquee select & undo/redo preserve handle lifecycle, and clear removes overlay cleanly
    ed.selection.clear()
    assert ov.children == []
    ed.handle_pointer_down(svg_mod.SVGEvent("pointerdown", target_id=doc.id, svg_x=5, svg_y=5))
    ed.handle_pointer_move(svg_mod.SVGEvent("pointermove", target_id=doc.id, svg_x=450, svg_y=310))
    assert any(
        op["op"] == "svg_insert" and op["node"].get("attrs", {}).get("stroke-dasharray") == "5 3"
        for op in emitted
    )
    ed.handle_pointer_up(svg_mod.SVGEvent("pointerup", target_id=doc.id, svg_x=450, svg_y=310))
    assert len(ed.selection.selected_nodes) == 2
    assert ed.history.undo()
    assert ed.history.redo()
    ed.dispose()
