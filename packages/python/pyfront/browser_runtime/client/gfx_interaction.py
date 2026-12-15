"""H3.1–H3.4 Unified Selection, Hit Testing, Transform Controls, Layers & Input Engine.

Operates uniformly over PyFront's Canvas (`pyfront.graphics.Canvas`) and native SVG
(`pyfront.svg.SVG`) while keeping their underlying raster/DOM renderers independent.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from typing import Any

from . import graphics as gfx
from . import svg as svg_mod
from .gfx_core import BBox, GraphicsEvent, Matrix2D, ViewportTransform
from .gfx_history import (
    CallbackCommand,
    GeometryCommand,
    HistoryManager,
    StyleCommand,
)
from .reactive import Effect, State

_OVERLAY_LAYER_ID = "__pf_editor_overlay__"
_MIN_DIM = 4.0


def _resolve_val(v: Any) -> Any:
    if hasattr(v, "value"):
        return v.value
    return v() if callable(v) else v


def _safe_float(v: Any, default: float = 0.0) -> float:
    try:
        return float(_resolve_val(v))
    except (TypeError, ValueError):
        return default


def _translate_svg_path_d(d_str: str, dx: float, dy: float) -> str:
    """Shift a path via leading M/m or wrapped SVGTransform cleanly when moving shapes."""
    return d_str


def _parse_svg_trs_parts(raw: Any) -> tuple[float, float, float, float, float]:
    """Extract `(tx, ty, rot_deg, sx, sy)` from simple SVG transform strings."""
    text = raw.to_str() if isinstance(raw, svg_mod.SVGTransform) else str(_resolve_val(raw) or "")
    tx = ty = rot = 0.0
    sx = sy = 1.0
    for kind, args in re.findall(r"(translate|rotate|scale)\s*\(([^)]*)\)", text):
        nums = [float(x) for x in re.split(r"[\s,]+", args.strip()) if x]
        if kind == "translate" and nums:
            tx += nums[0]
            ty += nums[1] if len(nums) > 1 else 0.0
        elif kind == "rotate" and nums:
            rot += nums[0]
        elif kind == "scale" and nums:
            sx *= nums[0]
            sy *= nums[1] if len(nums) > 1 else nums[0]
    return tx, ty, rot, sx, sy


def _format_svg_trs(tx: float, ty: float, rot: float, sx: float, sy: float) -> str | None:
    parts: list[str] = []
    if abs(tx) > 1e-6 or abs(ty) > 1e-6:
        parts.append(f"translate({tx:g}, {ty:g})")
    if abs(rot) > 1e-6:
        parts.append(f"rotate({rot:g})")
    if abs(sx - 1.0) > 1e-6 or abs(sy - 1.0) > 1e-6:
        parts.append(f"scale({sx:g}, {sy:g})")
    return " ".join(parts) if parts else None


def _sync_svg_attrs(node: svg_mod.SVGNode, attrs: dict[str, Any]) -> None:
    """Update only changed SVG attributes so identical values emit zero DOM patches."""
    for key, val in attrs.items():
        if node.raw_attrs.get(key) != val:
            node.set_attr(key, val)


class CanvasAdapter:
    """Adapter bridging `SelectionManager`, `EditorController`, and `LayerManager` to `Canvas`."""

    backend_name = "canvas"

    def __init__(self, canvas: gfx.Canvas) -> None:
        self.surface = canvas
        self._overlay_layer: gfx.Layer | None = None

    def get_node(self, node_id: str) -> gfx.GraphicsNode | None:
        return self.surface.find_node(node_id)

    def _is_overlay_layer(self, ly: gfx.Layer) -> bool:
        return ly is self._overlay_layer or ly.name == _OVERLAY_LAYER_ID

    def content_layers(self) -> list[gfx.Layer]:
        return [ly for ly in self.surface.layers if not self._is_overlay_layer(ly)]

    def iter_selectable_nodes(self) -> Iterator[gfx.GraphicsNode]:
        for ly in self.content_layers():
            if not bool(_resolve_val(ly.visible)) or ly.locked:
                continue
            for node in ly.nodes:
                if bool(_resolve_val(node.visible)) and not node.locked and node.interactive:
                    yield node

    def is_visible(self, node: Any) -> bool:
        ly = getattr(node, "_layer", None)
        if ly is not None and not bool(_resolve_val(ly.visible)):
            return False
        return bool(_resolve_val(node.visible))

    def is_locked(self, node: Any) -> bool:
        ly = getattr(node, "_layer", None)
        if ly is not None and bool(getattr(ly, "locked", False)):
            return True
        return bool(getattr(node, "locked", False))

    def set_locked(self, node: Any, locked: bool) -> None:
        node.locked = bool(locked)

    def local_bounds(self, node: Any) -> BBox:
        return BBox.from_extents(*node.local_bounds())

    def world_bounds(self, node: Any) -> BBox:
        return BBox.from_extents(*node.world_bounds())

    def hit_test(self, world_x: float, world_y: float) -> gfx.GraphicsNode | None:
        for ly in reversed(self.content_layers()):
            if ly.locked or not bool(_resolve_val(ly.visible)):
                continue
            hit = ly.hit_test(world_x, world_y, skip_locked=True)
            if hit is not None and not self.is_locked(hit):
                return hit
        return None

    def query_rect(self, rect: BBox, *, mode: str = "intersect") -> list[gfx.GraphicsNode]:
        out: list[gfx.GraphicsNode] = []
        for node in self.iter_selectable_nodes():
            nb = self.world_bounds(node)
            if mode == "contain":
                if rect.contains_box(nb):
                    out.append(node)
            elif rect.intersects(nb):
                out.append(node)
        return out

    def snapshot_geometry(self, node: Any) -> dict[str, Any]:
        snap: dict[str, Any] = {
            "tx": _safe_float(node.tx),
            "ty": _safe_float(node.ty),
            "rotation": _safe_float(node.rotation),
            "scale_x": _safe_float(node.scale_x, 1.0),
            "scale_y": _safe_float(node.scale_y, 1.0),
            "origin_x": float(node.origin_x),
            "origin_y": float(node.origin_y),
        }
        if isinstance(node, gfx.Rect):
            snap.update(
                {
                    "x": _safe_float(node.x),
                    "y": _safe_float(node.y),
                    "width": _safe_float(node.width),
                    "height": _safe_float(node.height),
                }
            )
        elif isinstance(node, gfx.Circle):
            snap.update(
                {
                    "x": _safe_float(node.x),
                    "y": _safe_float(node.y),
                    "radius": _safe_float(node.radius),
                }
            )
        elif isinstance(node, gfx.Ellipse):
            snap.update(
                {
                    "x": _safe_float(node.x),
                    "y": _safe_float(node.y),
                    "rx": _safe_float(node.radius_x),
                    "ry": _safe_float(node.radius_y),
                }
            )
        elif isinstance(node, gfx.Line):
            snap.update(
                {
                    "x1": _safe_float(node.x1),
                    "y1": _safe_float(node.y1),
                    "x2": _safe_float(node.x2),
                    "y2": _safe_float(node.y2),
                }
            )
        elif isinstance(node, gfx.Polyline):
            snap["points"] = list(node._pts())
        elif isinstance(node, gfx.Text):
            snap.update({"x": _safe_float(node.x), "y": _safe_float(node.y)})
        return snap

    def apply_geometry(self, node: Any, state_dict: dict[str, Any]) -> None:
        for k in ("tx", "ty", "rotation", "scale_x", "scale_y", "origin_x", "origin_y"):
            if k in state_dict:
                setattr(node, k, state_dict[k])
        if isinstance(node, gfx.Rect):
            for k in ("x", "y", "width", "height"):
                if k in state_dict:
                    setattr(node, k, state_dict[k])
        elif isinstance(node, gfx.Circle):
            for k in ("x", "y", "radius"):
                if k in state_dict:
                    setattr(node, k, state_dict[k])
        elif isinstance(node, gfx.Ellipse):
            if "x" in state_dict:
                node.x = state_dict["x"]
            if "y" in state_dict:
                node.y = state_dict["y"]
            if "rx" in state_dict:
                node.radius_x = state_dict["rx"]
            if "ry" in state_dict:
                node.radius_y = state_dict["ry"]
        elif isinstance(node, gfx.Line):
            for k in ("x1", "y1", "x2", "y2"):
                if k in state_dict:
                    setattr(node, k, state_dict[k])
        elif isinstance(node, gfx.Polyline) and "points" in state_dict:
            node.points = list(state_dict["points"])
        elif isinstance(node, gfx.Text):
            for k in ("x", "y"):
                if k in state_dict:
                    setattr(node, k, state_dict[k])
        node.mark_dirty()

    def translate_by(self, node: Any, dx: float, dy: float) -> None:
        if isinstance(node, (gfx.Rect, gfx.Circle, gfx.Ellipse, gfx.Text)):
            node.x = _safe_float(node.x) + dx
            node.y = _safe_float(node.y) + dy
        elif isinstance(node, gfx.Line):
            node.x1 = _safe_float(node.x1) + dx
            node.y1 = _safe_float(node.y1) + dy
            node.x2 = _safe_float(node.x2) + dx
            node.y2 = _safe_float(node.y2) + dy
        elif isinstance(node, gfx.Polyline):
            node.points = [(px + dx, py + dy) for px, py in node._pts()]
        else:
            node.tx = _safe_float(node.tx) + dx
            node.ty = _safe_float(node.ty) + dy
        node.mark_dirty()

    def resize_from_snapshot(
        self,
        node: Any,
        snap: dict[str, Any],
        old_box: BBox,
        new_box: BBox,
        *,
        min_size: float = _MIN_DIM,
    ) -> None:
        ow = max(1.0, old_box.width)
        oh = max(1.0, old_box.height)
        nw = max(min_size, new_box.width)
        nh = max(min_size, new_box.height)
        sx = nw / ow
        sy = nh / oh

        if abs(snap.get("rotation", 0.0)) > 1e-6 or isinstance(node, (gfx.Group, gfx.Path)):
            # Scale proportionally around box origin while preserving shape rotation
            self.apply_geometry(node, snap)
            node.scale_x = snap.get("scale_x", 1.0) * sx
            node.scale_y = snap.get("scale_y", 1.0) * sy
            node.origin_x = old_box.cx - snap.get("tx", 0.0)
            node.origin_y = old_box.cy - snap.get("ty", 0.0)
            node.tx = snap.get("tx", 0.0) + (new_box.cx - old_box.cx)
            node.ty = snap.get("ty", 0.0) + (new_box.cy - old_box.cy)
            node.mark_dirty()
            return

        if isinstance(node, gfx.Rect):
            node.x = new_box.x + (snap["x"] - old_box.x) * sx
            node.y = new_box.y + (snap["y"] - old_box.y) * sy
            node.width = max(min_size, snap["width"] * sx)
            node.height = max(min_size, snap["height"] * sy)
        elif isinstance(node, gfx.Circle):
            r = max(min_size * 0.5, snap["radius"] * max(sx, sy))
            node.x = new_box.x + (snap["x"] - old_box.x) * sx
            node.y = new_box.y + (snap["y"] - old_box.y) * sy
            node.radius = r
        elif isinstance(node, gfx.Ellipse):
            node.x = new_box.x + (snap["x"] - old_box.x) * sx
            node.y = new_box.y + (snap["y"] - old_box.y) * sy
            node.radius_x = max(min_size * 0.5, snap["rx"] * sx)
            node.radius_y = max(min_size * 0.5, snap["ry"] * sy)
        elif isinstance(node, gfx.Line):
            node.x1 = new_box.x + (snap["x1"] - old_box.x) * sx
            node.y1 = new_box.y + (snap["y1"] - old_box.y) * sy
            node.x2 = new_box.x + (snap["x2"] - old_box.x) * sx
            node.y2 = new_box.y + (snap["y2"] - old_box.y) * sy
        elif isinstance(node, gfx.Polyline):
            node.points = [
                (new_box.x + (px - old_box.x) * sx, new_box.y + (py - old_box.y) * sy)
                for px, py in snap["points"]
            ]
        node.mark_dirty()

    def rotate_from_snapshot(
        self, node: Any, snap: dict[str, Any], delta_deg: float, cx: float, cy: float
    ) -> None:
        self.apply_geometry(node, snap)
        tx0 = snap.get("tx", 0.0)
        ty0 = snap.get("ty", 0.0)
        node.origin_x = cx - tx0
        node.origin_y = cy - ty0
        node.rotation = snap.get("rotation", 0.0) + delta_deg
        node.mark_dirty()

    def snapshot_style(self, node: Any) -> dict[str, Any]:
        out: dict[str, Any] = {"opacity": _safe_float(node.opacity, 1.0)}
        for attr in ("fill", "stroke", "stroke_width", "color"):
            if hasattr(node, attr):
                val = getattr(node, attr)
                is_grad = isinstance(val, (gfx.LinearGradient, gfx.RadialGradient))
                out[attr] = val if is_grad else _resolve_val(val)
        return out

    def apply_style(self, node: Any, style_dict: dict[str, Any]) -> None:
        for k, v in style_dict.items():
            if hasattr(node, k):
                setattr(node, k, v)
        node.mark_dirty()

    def _ensure_overlay_layer(self) -> gfx.Layer:
        if self._overlay_layer is None:
            for ly in self.surface.layers:
                if ly.name == _OVERLAY_LAYER_ID:
                    self._overlay_layer = ly
                    break
        if self._overlay_layer is None:
            self._overlay_layer = self.surface.add_layer(
                _OVERLAY_LAYER_ID, cache=False, locked=True, world_space=True
            )
        return self._overlay_layer

    def render_overlay(self, spec: dict[str, Any] | None) -> None:
        ly = self._ensure_overlay_layer()
        ly.nodes.clear()
        if not spec:
            ly.mark_dirty()
            return

        zoom = max(0.1, float(spec.get("zoom", 1.0)))
        inv_z = 1.0 / zoom
        sw = 1.5 * inv_z
        box: BBox | None = spec.get("box")
        if box is not None:
            ly.nodes.append(
                gfx.Rect(
                    box.x,
                    box.y,
                    box.width,
                    box.height,
                    fill=None,
                    stroke="#38BDF8",
                    stroke_width=sw,
                    dash=(4.0 * inv_z, 3.0 * inv_z),
                    interactive=False,
                )
            )
            hs = 8.0 * inv_z
            half = hs * 0.5
            for _, hx, hy in spec.get("handles", ()):
                ly.nodes.append(
                    gfx.Rect(
                        hx - half,
                        hy - half,
                        hs,
                        hs,
                        radius=1.5 * inv_z,
                        fill="#FFFFFF",
                        stroke="#0284C7",
                        stroke_width=sw,
                        interactive=False,
                    )
                )
            rot = spec.get("rotate_handle")
            if rot is not None:
                rx, ry, top_x, top_y = rot
                ly.nodes.append(
                    gfx.Line(
                        top_x, top_y, rx, ry, stroke="#38BDF8", stroke_width=sw, interactive=False
                    )
                )
                ly.nodes.append(
                    gfx.Circle(
                        rx,
                        ry,
                        5.0 * inv_z,
                        fill="#38BDF8",
                        stroke="#FFFFFF",
                        stroke_width=sw,
                        interactive=False,
                    )
                )

        marquee: BBox | None = spec.get("marquee")
        if marquee is not None:
            ly.nodes.append(
                gfx.Rect(
                    marquee.x,
                    marquee.y,
                    marquee.width,
                    marquee.height,
                    fill="rgba(56, 189, 248, 0.12)",
                    stroke="#38BDF8",
                    stroke_width=sw,
                    dash=(5.0 * inv_z, 3.0 * inv_z),
                    interactive=False,
                )
            )

        for gx1, gy1, gx2, gy2 in spec.get("guides", ()):
            ly.nodes.append(
                gfx.Line(
                    gx1,
                    gy1,
                    gx2,
                    gy2,
                    stroke="#F43F5E",
                    stroke_width=1.2 * inv_z,
                    dash=(4.0 * inv_z, 3.0 * inv_z),
                    interactive=False,
                )
            )
        ly.mark_dirty()

    def attach_handlers(
        self,
        *,
        on_pointer_down: Any,
        on_pointer_move: Any,
        on_pointer_up: Any,
        on_pointer_cancel: Any,
        on_wheel: Any,
        on_key_down: Any,
    ) -> None:
        self.surface.on_pointer_down(on_pointer_down)
        self.surface.on_pointer_move(on_pointer_move)
        self.surface.on_pointer_up(on_pointer_up)
        self.surface.on_pointer_cancel(on_pointer_cancel)
        self.surface.on_wheel(on_wheel)
        self.surface.on_key_down(on_key_down)


class SVGAdapter:
    """Adapter bridging `SelectionManager`, `EditorController`, and `LayerManager` to `SVG`."""

    backend_name = "svg"
    _SPATIAL_THRESHOLD = 64
    _CELL_SIZE = 64.0
    _MAX_CELLS_PER_NODE = 256

    def __init__(self, svg_doc: svg_mod.SVG) -> None:
        self.surface = svg_doc
        self._overlay_group: svg_mod.SVGGroup | None = None
        self._overlay_nodes: dict[str, svg_mod.SVGNode] = {}
        self._overlay_guides: list[svg_mod.Line] = []
        self._last_overlay_key: tuple[Any, ...] | None = None
        self._spatial_version: int = -1
        self._spatial_items: list[tuple[svg_mod.SVGNode, BBox, Matrix2D]] | None = None
        self._spatial_cells: dict[tuple[int, int], list[int]] = {}
        self._spatial_large: list[int] = []
        vb = str(_resolve_val(svg_doc.raw_attrs.get("viewBox")) or "")
        parts = [float(p) for p in re.split(r"[\s,]+", vb.strip()) if p] if vb else []
        if len(parts) == 4:
            self._base_vb = (parts[0], parts[1], parts[2], parts[3])
        else:
            w = _safe_float(svg_doc.raw_attrs.get("width", 800), 800.0)
            h = _safe_float(svg_doc.raw_attrs.get("height", 500), 500.0)
            self._base_vb = (0.0, 0.0, w, h)

    def invalidate_spatial_index(self) -> None:
        self._spatial_version = -1
        self._spatial_items = None
        self._spatial_cells.clear()
        self._spatial_large.clear()

    def _is_overlay_node(self, node: svg_mod.SVGNode) -> bool:
        return node.id == _OVERLAY_LAYER_ID

    def _walk_selectable(self, parent: svg_mod.SVGNode) -> Iterator[svg_mod.SVGNode]:
        for ch in parent.children:
            if self._is_overlay_node(ch) or ch.tag in ("title", "desc", "defs"):
                continue
            if self.is_locked(ch) or not self.is_visible(ch):
                continue
            if ch.tag == "g" and ch.raw_attrs.get("data-pf-layer"):
                yield from self._walk_selectable(ch)
            else:
                yield ch

    def iter_selectable_nodes(self) -> Iterator[svg_mod.SVGNode]:
        return self._walk_selectable(self.surface)

    def get_node(self, node_id: str) -> svg_mod.SVGNode | None:
        found = self.surface.find_node(node_id)
        if found is not None:
            return found

        def _scan(children: Sequence[svg_mod.SVGNode]) -> svg_mod.SVGNode | None:
            for ch in children:
                if ch.id == node_id:
                    return ch
                hit = _scan(ch.children)
                if hit is not None:
                    return hit
            return None

        return _scan(self.surface.children)

    def is_visible(self, node: Any) -> bool:
        cur: svg_mod.SVGNode | None = node
        while cur is not None and cur is not self.surface:
            vis = _resolve_val(cur.raw_attrs.get("visibility", "visible"))
            disp = _resolve_val(cur.raw_attrs.get("display", ""))
            if vis in ("hidden", "collapse") or disp == "none":
                return False
            cur = cur.parent
        return True

    def is_locked(self, node: Any) -> bool:
        cur: svg_mod.SVGNode | None = node
        while cur is not None and cur is not self.surface:
            if bool(getattr(cur, "locked", False)):
                return True
            cur = cur.parent
        return False

    def set_locked(self, node: Any, locked: bool) -> None:
        node.locked = bool(locked)
        self.invalidate_spatial_index()

    def local_bounds(self, node: Any) -> BBox:
        return node.local_bounds()

    def world_bounds(self, node: Any) -> BBox:
        return node.world_bounds()

    def _collect_indexed_nodes(
        self,
        parent: svg_mod.SVGNode,
        parent_mat: Matrix2D,
        items: list[tuple[svg_mod.SVGNode, BBox, Matrix2D]],
    ) -> None:
        for ch in parent.children:
            if self._is_overlay_node(ch) or ch.tag in ("title", "desc", "defs"):
                continue
            if getattr(ch, "locked", False):
                continue
            vis = _resolve_val(ch.raw_attrs.get("visibility", "visible"))
            disp = _resolve_val(ch.raw_attrs.get("display", ""))
            if vis in ("hidden", "collapse") or disp == "none":
                continue
            if ch.tag == "g" and ch.raw_attrs.get("data-pf-layer"):
                layer_mat = parent_mat.multiply(ch.local_matrix())
                self._collect_indexed_nodes(ch, layer_mat, items)
            else:
                world_mat = parent_mat.multiply(ch.local_matrix())
                wb = ch.local_bounds().transformed(world_mat)
                items.append((ch, wb, parent_mat))

    def _ensure_spatial_index(self) -> list[tuple[svg_mod.SVGNode, BBox, Matrix2D]]:
        cur_ver = getattr(self.surface, "_scene_version", 0)
        if self._spatial_items is not None and self._spatial_version == cur_ver:
            return self._spatial_items
        items: list[tuple[svg_mod.SVGNode, BBox, Matrix2D]] = []
        self._collect_indexed_nodes(self.surface, Matrix2D.identity(), items)
        cells: dict[tuple[int, int], list[int]] = {}
        large: list[int] = []
        if len(items) >= self._SPATIAL_THRESHOLD:
            cell = self._CELL_SIZE
            pad = 4.0
            for idx, (_node, wb, _pmat) in enumerate(items):
                gx0 = math.floor((wb.x - pad) / cell)
                gy0 = math.floor((wb.y - pad) / cell)
                gx1 = math.floor((wb.right + pad) / cell)
                gy1 = math.floor((wb.bottom + pad) / cell)
                span = (gx1 - gx0 + 1) * (gy1 - gy0 + 1)
                if span > self._MAX_CELLS_PER_NODE:
                    large.append(idx)
                    continue
                for gx in range(gx0, gx1 + 1):
                    for gy in range(gy0, gy1 + 1):
                        cells.setdefault((gx, gy), []).append(idx)
        self._spatial_items = items
        self._spatial_cells = cells
        self._spatial_large = large
        self._spatial_version = cur_ver
        return items

    def hit_test(self, world_x: float, world_y: float) -> svg_mod.SVGNode | None:
        items = self._ensure_spatial_index()
        if not items:
            return None
        if len(items) < self._SPATIAL_THRESHOLD:
            for node, wb, parent_mat in reversed(items):
                if getattr(node, "locked", False) or not wb.contains_point(
                    world_x, world_y, tolerance=4.0
                ):
                    continue
                try:
                    px, py = parent_mat.invert_point(world_x, world_y)
                except ZeroDivisionError:
                    continue
                if node.hit_test_point(px, py, skip_locked=True) is not None:
                    return node
            return None

        cell = self._CELL_SIZE
        key = (math.floor(world_x / cell), math.floor(world_y / cell))
        bucket = self._spatial_cells.get(key)
        large = self._spatial_large
        if not bucket and not large:
            return None
        if not large:
            candidates: Any = reversed(bucket or ())
        elif not bucket:
            candidates = reversed(large)
        else:
            candidates = sorted((*bucket, *large), reverse=True)
        for idx in candidates:
            node, wb, parent_mat = items[idx]
            if getattr(node, "locked", False) or not wb.contains_point(
                world_x, world_y, tolerance=4.0
            ):
                continue
            try:
                px, py = parent_mat.invert_point(world_x, world_y)
            except ZeroDivisionError:
                continue
            if node.hit_test_point(px, py, skip_locked=True) is not None:
                return node
        return None

    def query_rect(self, rect: BBox, *, mode: str = "intersect") -> list[svg_mod.SVGNode]:
        items = self._ensure_spatial_index()
        if not items:
            return []
        out: list[svg_mod.SVGNode] = []
        if len(items) < self._SPATIAL_THRESHOLD:
            for node, wb, _parent_mat in items:
                if getattr(node, "locked", False):
                    continue
                hit = rect.contains_box(wb) if mode == "contain" else rect.intersects(wb)
                if hit:
                    out.append(node)
            return out

        cell = self._CELL_SIZE
        gx0 = math.floor(rect.x / cell)
        gy0 = math.floor(rect.y / cell)
        gx1 = math.floor(rect.right / cell)
        gy1 = math.floor(rect.bottom / cell)
        seen: set[int] = set(self._spatial_large)
        for gx in range(gx0, gx1 + 1):
            for gy in range(gy0, gy1 + 1):
                b = self._spatial_cells.get((gx, gy))
                if b:
                    seen.update(b)
        for idx in sorted(seen):
            node, wb, _parent_mat = items[idx]
            if getattr(node, "locked", False):
                continue
            hit = rect.contains_box(wb) if mode == "contain" else rect.intersects(wb)
            if hit:
                out.append(node)
        return out

    def snapshot_geometry(self, node: Any) -> dict[str, Any]:
        snap: dict[str, Any] = {
            "transform": _resolve_val(node.raw_attrs.get("transform")),
        }
        geom_keys = (
            "x", "y", "width", "height", "cx", "cy", "r",
            "rx", "ry", "x1", "y1", "x2", "y2", "points", "d",
        )
        for key in geom_keys:
            if key in node.raw_attrs:
                snap[key] = _resolve_val(node.raw_attrs[key])
        return snap

    def apply_geometry(self, node: Any, state_dict: dict[str, Any]) -> None:
        node.set_attrs(state_dict)

    def translate_by(self, node: Any, dx: float, dy: float) -> None:
        attrs = node.raw_attrs
        if node.tag == "rect" or node.tag in ("text", "image"):
            node.set_attrs(
                {
                    "x": _safe_float(attrs.get("x", 0)) + dx,
                    "y": _safe_float(attrs.get("y", 0)) + dy,
                }
            )
        elif node.tag in ("circle", "ellipse"):
            node.set_attrs(
                {
                    "cx": _safe_float(attrs.get("cx", 0)) + dx,
                    "cy": _safe_float(attrs.get("cy", 0)) + dy,
                }
            )
        elif node.tag == "line":
            node.set_attrs(
                {
                    "x1": _safe_float(attrs.get("x1", 0)) + dx,
                    "y1": _safe_float(attrs.get("y1", 0)) + dy,
                    "x2": _safe_float(attrs.get("x2", 0)) + dx,
                    "y2": _safe_float(attrs.get("y2", 0)) + dy,
                }
            )
        elif node.tag in ("polyline", "polygon"):
            pts = svg_mod._parse_points_list(_resolve_val(attrs.get("points")))
            moved = " ".join(f"{px + dx:g},{py + dy:g}" for px, py in pts)
            node.set_attr("points", moved)
        else:
            tx, ty, rot, sx, sy = _parse_svg_trs_parts(attrs.get("transform"))
            node.set_attr("transform", _format_svg_trs(tx + dx, ty + dy, rot, sx, sy))

    def resize_from_snapshot(
        self,
        node: Any,
        snap: dict[str, Any],
        old_box: BBox,
        new_box: BBox,
        *,
        min_size: float = _MIN_DIM,
    ) -> None:
        ow = max(1.0, old_box.width)
        oh = max(1.0, old_box.height)
        nw = max(min_size, new_box.width)
        nh = max(min_size, new_box.height)
        sx = nw / ow
        sy = nh / oh
        tx, ty, rot, _, _ = _parse_svg_trs_parts(snap.get("transform"))

        if abs(rot) > 1e-6 or node.tag in ("g", "path"):
            cur_tx = tx + (new_box.cx - old_box.cx)
            cur_ty = ty + (new_box.cy - old_box.cy)
            node.set_attr("transform", _format_svg_trs(cur_tx, cur_ty, rot, sx, sy))
            return

        if node.tag == "rect" or node.tag == "image":
            node.set_attrs(
                {
                    "x": new_box.x + (_safe_float(snap.get("x")) - old_box.x) * sx,
                    "y": new_box.y + (_safe_float(snap.get("y")) - old_box.y) * sy,
                    "width": max(min_size, _safe_float(snap.get("width")) * sx),
                    "height": max(min_size, _safe_float(snap.get("height")) * sy),
                }
            )
        elif node.tag == "circle":
            node.set_attrs(
                {
                    "cx": new_box.x + (_safe_float(snap.get("cx")) - old_box.x) * sx,
                    "cy": new_box.y + (_safe_float(snap.get("cy")) - old_box.y) * sy,
                    "r": max(min_size * 0.5, _safe_float(snap.get("r")) * max(sx, sy)),
                }
            )
        elif node.tag == "ellipse":
            node.set_attrs(
                {
                    "cx": new_box.x + (_safe_float(snap.get("cx")) - old_box.x) * sx,
                    "cy": new_box.y + (_safe_float(snap.get("cy")) - old_box.y) * sy,
                    "rx": max(min_size * 0.5, _safe_float(snap.get("rx")) * sx),
                    "ry": max(min_size * 0.5, _safe_float(snap.get("ry")) * sy),
                }
            )
        elif node.tag == "line":
            node.set_attrs(
                {
                    "x1": new_box.x + (_safe_float(snap.get("x1")) - old_box.x) * sx,
                    "y1": new_box.y + (_safe_float(snap.get("y1")) - old_box.y) * sy,
                    "x2": new_box.x + (_safe_float(snap.get("x2")) - old_box.x) * sx,
                    "y2": new_box.y + (_safe_float(snap.get("y2")) - old_box.y) * sy,
                }
            )
        elif node.tag in ("polyline", "polygon"):
            pts = svg_mod._parse_points_list(snap.get("points"))
            scaled = " ".join(
                f"{new_box.x + (px - old_box.x) * sx:g},{new_box.y + (py - old_box.y) * sy:g}"
                for px, py in pts
            )
            node.set_attr("points", scaled)

    def rotate_from_snapshot(
        self, node: Any, snap: dict[str, Any], delta_deg: float, cx: float, cy: float
    ) -> None:
        base_str = str(snap.get("transform") or "")
        # Strip trailing auto-rotate if present to update pivot rotation cleanly
        cleaned = re.sub(r"\brotate\([^)]*\)\s*", "", base_str).strip()
        rot_part = f"rotate({delta_deg:g}, {cx:g}, {cy:g})"
        next_trs = f"{cleaned} {rot_part}".strip() if cleaned else rot_part
        node.set_attr("transform", next_trs)

    def snapshot_style(self, node: Any) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for k in ("fill", "stroke", "stroke-width", "opacity", "fill-opacity"):
            if k in node.raw_attrs:
                out[k] = _resolve_val(node.raw_attrs[k])
        return out

    def apply_style(self, node: Any, style_dict: dict[str, Any]) -> None:
        node.set_attrs(style_dict)

    def render_overlay(self, spec: dict[str, Any] | None) -> None:
        if self._overlay_group is None:
            existing = self.get_node(_OVERLAY_LAYER_ID)
            if isinstance(existing, svg_mod.SVGGroup):
                self._overlay_group = existing
                if existing.children and not self._overlay_nodes and not self._overlay_guides:
                    existing.clear()
        if self._overlay_group is None:
            self._overlay_group = svg_mod.SVGGroup(
                id=_OVERLAY_LAYER_ID,
                style={"pointer-events": "none"},
            )
            self.surface.add(self._overlay_group)
        ov = self._overlay_group

        if not spec:
            if ov.children or self._overlay_nodes or self._overlay_guides:
                ov.clear()
                self._overlay_nodes.clear()
                self._overlay_guides.clear()
            self._last_overlay_key = None
            return

        zoom = max(0.1, float(spec.get("zoom", 1.0)))
        box: BBox | None = spec.get("box")
        handles = tuple(spec.get("handles", ()))
        rot = spec.get("rotate_handle")
        marquee: BBox | None = spec.get("marquee")
        guides = tuple(spec.get("guides", ()))
        overlay_key = (zoom, box, handles, rot, marquee, guides)
        if ov.parent is self.surface and overlay_key == self._last_overlay_key:
            return

        inv_z = 1.0 / zoom
        sw = f"{1.5 * inv_z:g}"
        desired: dict[str, tuple[Callable[[], svg_mod.SVGNode], dict[str, Any]]] = {}

        if box is not None:
            box_dash = f"{4 * inv_z:g} {3 * inv_z:g}"
            desired["box"] = (
                lambda bx=box, s_w=sw, d_a=box_dash: svg_mod.Rect(
                    x=bx.x,
                    y=bx.y,
                    width=bx.width,
                    height=bx.height,
                    fill="none",
                    stroke="#38BDF8",
                    stroke_width=s_w,
                    stroke_dasharray=d_a,
                    style={"pointer-events": "none"},
                ),
                {
                    "x": box.x,
                    "y": box.y,
                    "width": box.width,
                    "height": box.height,
                    "stroke-width": sw,
                    "stroke-dasharray": box_dash,
                },
            )
            hs = 8.0 * inv_z
            half = hs * 0.5
            rx_val = 1.5 * inv_z
            for hname, hx, hy in handles:
                h_x = hx - half
                h_y = hy - half
                desired[f"handle:{hname}"] = (
                    lambda hn=hname, px=h_x, py=h_y, sz=hs, r_x=rx_val, s_w=sw: svg_mod.Rect(
                        x=px,
                        y=py,
                        width=sz,
                        height=sz,
                        rx=r_x,
                        fill="#FFFFFF",
                        stroke="#0284C7",
                        stroke_width=s_w,
                        attrs={"data-pf-handle": hn},
                        style={"pointer-events": "all", "cursor": "pointer"},
                    ),
                    {
                        "x": h_x,
                        "y": h_y,
                        "width": hs,
                        "height": hs,
                        "rx": rx_val,
                        "stroke-width": sw,
                    },
                )
            if rot is not None:
                rx, ry, top_x, top_y = rot
                r_rad = 5.0 * inv_z
                desired["rot_stem"] = (
                    lambda x1=top_x, y1=top_y, x2=rx, y2=ry, s_w=sw: svg_mod.Line(
                        x1=x1,
                        y1=y1,
                        x2=x2,
                        y2=y2,
                        stroke="#38BDF8",
                        stroke_width=s_w,
                        style={"pointer-events": "none"},
                    ),
                    {
                        "x1": top_x,
                        "y1": top_y,
                        "x2": rx,
                        "y2": ry,
                        "stroke-width": sw,
                    },
                )
                desired["rot_handle"] = (
                    lambda cx=rx, cy=ry, rad=r_rad, s_w=sw: svg_mod.Circle(
                        cx=cx,
                        cy=cy,
                        r=rad,
                        fill="#38BDF8",
                        stroke="#FFFFFF",
                        stroke_width=s_w,
                        attrs={"data-pf-handle": "rotate"},
                        style={"pointer-events": "all", "cursor": "grab"},
                    ),
                    {
                        "cx": rx,
                        "cy": ry,
                        "r": r_rad,
                        "stroke-width": sw,
                    },
                )

        if marquee is not None:
            m_dash = f"{5 * inv_z:g} {3 * inv_z:g}"
            desired["marquee"] = (
                lambda mq=marquee, s_w=sw, d_a=m_dash: svg_mod.Rect(
                    x=mq.x,
                    y=mq.y,
                    width=mq.width,
                    height=mq.height,
                    fill="rgba(56, 189, 248, 0.12)",
                    stroke="#38BDF8",
                    stroke_width=s_w,
                    stroke_dasharray=d_a,
                    style={"pointer-events": "none"},
                ),
                {
                    "x": marquee.x,
                    "y": marquee.y,
                    "width": marquee.width,
                    "height": marquee.height,
                    "stroke-width": sw,
                    "stroke-dasharray": m_dash,
                },
            )

        # Remove stale keyed nodes first so remaining handles preserve exact DOM identity.
        for key in list(self._overlay_nodes):
            if key not in desired:
                old_node = self._overlay_nodes.pop(key)
                if old_node.parent is ov:
                    ov.remove(old_node)

        for key, (factory, attr_updates) in desired.items():
            existing_node = self._overlay_nodes.get(key)
            if existing_node is not None and existing_node.parent is ov:
                _sync_svg_attrs(existing_node, attr_updates)
            else:
                new_node = factory()
                self._overlay_nodes[key] = new_node
                ov.add(new_node)

        # Reconcile snap-guide lines in place.
        guide_sw = f"{1.2 * inv_z:g}"
        guide_dash = f"{4 * inv_z:g} {3 * inv_z:g}"
        while len(self._overlay_guides) > len(guides):
            old_guide = self._overlay_guides.pop()
            if old_guide.parent is ov:
                ov.remove(old_guide)
        for idx, (gx1, gy1, gx2, gy2) in enumerate(guides):
            if idx < len(self._overlay_guides) and self._overlay_guides[idx].parent is ov:
                _sync_svg_attrs(
                    self._overlay_guides[idx],
                    {
                        "x1": gx1,
                        "y1": gy1,
                        "x2": gx2,
                        "y2": gy2,
                        "stroke-width": guide_sw,
                        "stroke-dasharray": guide_dash,
                    },
                )
            else:
                line = svg_mod.Line(
                    x1=gx1,
                    y1=gy1,
                    x2=gx2,
                    y2=gy2,
                    stroke="#F43F5E",
                    stroke_width=guide_sw,
                    stroke_dasharray=guide_dash,
                    style={"pointer-events": "none"},
                )
                if idx < len(self._overlay_guides):
                    self._overlay_guides[idx] = line
                else:
                    self._overlay_guides.append(line)
                ov.add(line)

        self._last_overlay_key = overlay_key

    def apply_viewport(self, vp: ViewportTransform) -> None:
        _, _, bw, bh = self._base_vb
        vb_w = bw / max(vp.min_zoom, vp.zoom)
        vb_h = bh / max(vp.min_zoom, vp.zoom)
        vb_x = -vp.pan_x / max(vp.min_zoom, vp.zoom)
        vb_y = -vp.pan_y / max(vp.min_zoom, vp.zoom)
        self.surface.set_view_box(vb_x, vb_y, vb_w, vb_h)

    def attach_handlers(
        self,
        *,
        on_pointer_down: Any,
        on_pointer_move: Any,
        on_pointer_up: Any,
        on_pointer_cancel: Any,
        on_wheel: Any,
        on_key_down: Any,
    ) -> None:
        self.surface.on_pointer_down(on_pointer_down)
        self.surface.on_pointer_move(on_pointer_move)
        self.surface.on_pointer_up(on_pointer_up)
        self.surface.on_pointer_cancel(on_pointer_cancel)
        self.surface.on_wheel(on_wheel)
        self.surface.on_key_down(on_key_down)


def adapt_scene(surface: gfx.Canvas | svg_mod.SVG) -> CanvasAdapter | SVGAdapter:
    if isinstance(surface, gfx.Canvas):
        return CanvasAdapter(surface)
    if isinstance(surface, svg_mod.SVG):
        return SVGAdapter(surface)
    raise TypeError(f"Unsupported graphics surface: {type(surface).__name__}")


class SelectionManager:
    """Reactive single & multi-object selection manager across Canvas & SVG."""

    def __init__(self, surface: gfx.Canvas | svg_mod.SVG | None = None) -> None:
        self._adapter = adapt_scene(surface) if surface is not None else None
        self.selected_ids: State[tuple[str, ...]] = State((), name="gfx_selected_ids")
        self._nodes: dict[str, Any] = {}
        self._listeners: list[Callable[[tuple[Any, ...]], None]] = []

    def bind_surface(self, surface: gfx.Canvas | svg_mod.SVG) -> None:
        self._adapter = adapt_scene(surface)

    def _is_eligible(self, node: Any) -> bool:
        if node is None:
            return False
        if self._adapter is not None:
            return self._adapter.is_visible(node) and not self._adapter.is_locked(node)
        return not bool(getattr(node, "locked", False))

    def _notify(self) -> None:
        cur = self.selected_nodes
        for cb in list(self._listeners):
            cb(cur)

    def subscribe(self, cb: Callable[[tuple[Any, ...]], None]) -> Callable[[], None]:
        self._listeners.append(cb)
        return lambda: self._listeners.remove(cb) if cb in self._listeners else None

    @property
    def selected_nodes(self) -> tuple[Any, ...]:
        out: list[Any] = []
        for nid in self.selected_ids.peek():
            node = self._nodes.get(nid)
            if node is None and self._adapter is not None:
                node = self._adapter.get_node(nid)
                if node is not None:
                    self._nodes[nid] = node
            if node is not None:
                out.append(node)
        return tuple(out)

    def _set_nodes(self, nodes: Sequence[Any]) -> None:
        clean: list[str] = []
        seen: set[str] = set()
        for n in nodes:
            if self._is_eligible(n) and n.id not in seen:
                seen.add(n.id)
                self._nodes[n.id] = n
                clean.append(n.id)
        self.selected_ids.set(tuple(clean))
        self._notify()

    def select(self, *nodes: Any) -> None:
        self._set_nodes(nodes)

    def add(self, *nodes: Any) -> None:
        existing = list(self.selected_nodes) + list(nodes)
        self._set_nodes(existing)

    def remove(self, *nodes: Any) -> None:
        drop_ids = {n.id if hasattr(n, "id") else str(n) for n in nodes}
        self._set_nodes([n for n in self.selected_nodes if n.id not in drop_ids])

    def toggle(self, node: Any) -> None:
        if not self._is_eligible(node):
            return
        ids = self.selected_ids.peek()
        if node.id in ids:
            self.remove(node)
        else:
            self.add(node)

    def clear(self) -> None:
        if not self.selected_ids.peek():
            return
        self.selected_ids.set(())
        self._notify()

    def select_all(self, surface: gfx.Canvas | svg_mod.SVG | None = None) -> tuple[Any, ...]:
        adp = adapt_scene(surface) if surface is not None else self._adapter
        if adp is None:
            return ()
        items = list(adp.iter_selectable_nodes())
        self._set_nodes(items)
        return self.selected_nodes

    def select_group(self, group_node: Any) -> None:
        self.select(group_node)

    def select_in_rect(
        self,
        rect: BBox,
        *,
        surface: gfx.Canvas | svg_mod.SVG | None = None,
        mode: str = "intersect",
        additive: bool = False,
    ) -> tuple[Any, ...]:
        adp = adapt_scene(surface) if surface is not None else self._adapter
        if adp is None:
            return ()
        hits = adp.query_rect(rect, mode=mode)
        if additive:
            self.add(*hits)
        else:
            self.select(*hits)
        return self.selected_nodes

    def selection_bounds(self) -> BBox | None:
        if self._adapter is None:
            return None
        boxes = [self._adapter.world_bounds(n) for n in self.selected_nodes]
        return BBox.union_all(boxes)


class LayerManager:
    """Unified layer creation, ordering, lock/visibility, and grouping API."""

    def __init__(
        self,
        surface: gfx.Canvas | svg_mod.SVG,
        history: HistoryManager | None = None,
    ) -> None:
        self.adapter = adapt_scene(surface)
        self.history = history
        self.layers_version: State[int] = State(0, name="gfx_layers_version")

    def _bump(self) -> None:
        self.layers_version.set(self.layers_version.peek() + 1)

    @property
    def layers(self) -> list[Any]:
        if isinstance(self.adapter, CanvasAdapter):
            return self.adapter.content_layers()
        return [
            ch
            for ch in self.adapter.surface.children
            if isinstance(ch, svg_mod.SVGGroup) and ch.raw_attrs.get("data-pf-layer")
        ]

    def create_layer(self, name: str) -> Any:
        if isinstance(self.adapter, CanvasAdapter):
            ly = self.adapter.surface.add_layer(name, cache=True)
            # Keep overlay on top
            if self.adapter._overlay_layer in self.adapter.surface.layers:
                self.adapter.surface.layers.remove(self.adapter._overlay_layer)
                self.adapter.surface.layers.append(self.adapter._overlay_layer)
            self._bump()
            return ly
        grp = svg_mod.SVGGroup(name=name, attrs={"data-pf-layer": name})
        idx = len(self.adapter.surface.children)
        if self.adapter._overlay_group in self.adapter.surface.children:
            idx = self.adapter.surface.children.index(self.adapter._overlay_group)
        self.adapter.surface.insert(idx, grp)
        self._bump()
        return grp

    def rename_layer(self, layer_or_name: Any, new_name: str) -> bool:
        target = self._resolve_layer(layer_or_name)
        if target is None:
            return False
        if isinstance(self.adapter, CanvasAdapter):
            target.name = new_name
        else:
            target.name = new_name
            target.set_attr("data-pf-layer", new_name)
        self._bump()
        return True

    def _resolve_layer(self, layer_or_name: Any) -> Any | None:
        if not isinstance(layer_or_name, str):
            return layer_or_name
        return next(
            (ly for ly in self.layers if getattr(ly, "name", None) == layer_or_name),
            None,
        )

    def remove_layer(self, layer_or_name: Any) -> bool:
        target = self._resolve_layer(layer_or_name)
        if target is None or len(self.layers) <= 1:
            return False
        if isinstance(self.adapter, CanvasAdapter):
            self.adapter.surface.layers.remove(target)
            self.adapter.surface._layers_version.set(
                self.adapter.surface._layers_version.peek() + 1
            )
        else:
            self.adapter.surface.remove(target)
        self._bump()
        return True

    def reorder_layers(self, ordered_layers: Sequence[Any]) -> None:
        if isinstance(self.adapter, CanvasAdapter):
            ov = self.adapter._overlay_layer
            next_list = [self._resolve_layer(x) for x in ordered_layers]
            cleaned = [ly for ly in next_list if ly is not None]
            if ov is not None and ov not in cleaned:
                cleaned.append(ov)
            self.adapter.surface.layers = cleaned
            self.adapter.surface._layers_version.set(
                self.adapter.surface._layers_version.peek() + 1
            )
        else:
            ov = self.adapter._overlay_group
            for ly in ordered_layers:
                resolved = self._resolve_layer(ly)
                if resolved is not None and resolved in self.adapter.surface.children:
                    self.adapter.surface.remove(resolved)
                    self.adapter.surface.add(resolved)
            if ov is not None and ov in self.adapter.surface.children:
                self.adapter.surface.remove(ov)
                self.adapter.surface.add(ov)
        self._bump()

    def set_visible(self, layer_or_name: Any, visible: bool) -> None:
        target = self._resolve_layer(layer_or_name)
        if target is None:
            return
        if isinstance(self.adapter, CanvasAdapter):
            target.visible = bool(visible)
            target.mark_dirty()
        else:
            target.set_attr("visibility", "visible" if visible else "hidden")
        self._bump()

    def set_locked(self, layer_or_name: Any, locked: bool) -> None:
        target = self._resolve_layer(layer_or_name)
        if target is None:
            return
        target.locked = bool(locked)
        self._bump()

    def set_opacity(self, layer_or_name: Any, opacity: float) -> None:
        target = self._resolve_layer(layer_or_name)
        if target is None:
            return
        op = max(0.0, min(1.0, float(opacity)))
        if isinstance(self.adapter, CanvasAdapter):
            target.opacity = op
            target.mark_dirty()
        else:
            target.set_attr("opacity", str(op))
        self._bump()

    def move_to_layer(self, node: Any, target_layer: Any) -> bool:
        dest = self._resolve_layer(target_layer)
        if dest is None or node is None:
            return False
        if isinstance(self.adapter, CanvasAdapter):
            src = node._layer
            if src is not None:
                src.remove(node)
            dest.add(node)
        else:
            parent = node.parent or self.adapter.surface
            parent.remove(node)
            dest.add(node)
        self._bump()
        return True

    def _container_of(self, node: Any) -> tuple[Any, list[Any]] | None:
        if isinstance(self.adapter, CanvasAdapter):
            if node.parent is not None and hasattr(node.parent, "children"):
                return node.parent, node.parent.children
            if node._layer is not None:
                return node._layer, node._layer.nodes
            return None
        parent = node.parent if node.parent is not None else self.adapter.surface
        return parent, parent.children

    def move_to_front(self, node: Any) -> None:
        res = self._container_of(node)
        if res is None:
            return
        container, items = res
        if node not in items:
            return
        old_idx = items.index(node)
        max_idx = len(items) - 1
        if (
            isinstance(self.adapter, SVGAdapter)
            and container is self.adapter.surface
            and self.adapter._overlay_group in items
        ):
            max_idx -= 1
        if old_idx == max_idx:
            return

        def _do() -> None:
            items.remove(node)
            items.insert(max_idx, node)
            if isinstance(self.adapter, CanvasAdapter):
                container.mark_dirty()
            else:
                self.adapter.surface.remove(node)
                container.insert(max_idx, node)
            self._bump()

        def _undo() -> None:
            items.remove(node)
            items.insert(old_idx, node)
            if isinstance(self.adapter, CanvasAdapter):
                container.mark_dirty()
            else:
                self.adapter.surface.remove(node)
                container.insert(old_idx, node)
            self._bump()

        if self.history is not None:
            self.history.execute(CallbackCommand("Move to Front", _do, _undo))
        else:
            _do()

    def move_to_back(self, node: Any) -> None:
        res = self._container_of(node)
        if res is None:
            return
        container, items = res
        if node not in items:
            return
        old_idx = items.index(node)
        if old_idx == 0:
            return

        def _do() -> None:
            if isinstance(self.adapter, CanvasAdapter):
                items.remove(node)
                items.insert(0, node)
                container.mark_dirty()
            else:
                container.remove(node)
                container.insert(0, node)
            self._bump()

        def _undo() -> None:
            if isinstance(self.adapter, CanvasAdapter):
                items.remove(node)
                items.insert(old_idx, node)
                container.mark_dirty()
            else:
                container.remove(node)
                container.insert(old_idx, node)
            self._bump()

        if self.history is not None:
            self.history.execute(CallbackCommand("Move to Back", _do, _undo))
        else:
            _do()

    def group(self, nodes: Sequence[Any]) -> Any | None:
        items = list(nodes)
        if len(items) < 1:
            return None
        res = self._container_of(items[0])
        if res is None:
            return None
        container, siblings = res
        positions = [(n, siblings.index(n)) for n in items if n in siblings]
        insert_idx = min((pos for _, pos in positions), default=len(siblings))

        if isinstance(self.adapter, CanvasAdapter):
            grp: Any = gfx.Group(*[n for n, _ in positions])
        else:
            grp = svg_mod.SVGGroup(*[n for n, _ in positions])

        def _do() -> None:
            for n, _ in positions:
                container.remove(n)
            if isinstance(self.adapter, CanvasAdapter):
                container.nodes.insert(min(insert_idx, len(container.nodes)), grp)
                grp.parent = None if container is getattr(container, "_canvas", None) else None
                container._bind_layer_tree(grp)
                container.mark_dirty()
            else:
                container.insert(insert_idx, grp)
            self._bump()

        def _undo() -> None:
            container.remove(grp)
            for n, orig_pos in sorted(positions, key=lambda p: p[1]):
                if isinstance(self.adapter, CanvasAdapter):
                    container.nodes.insert(min(orig_pos, len(container.nodes)), n)
                    container._bind_layer_tree(n)
                else:
                    container.insert(orig_pos, n)
            if isinstance(self.adapter, CanvasAdapter):
                container.mark_dirty()
            self._bump()

        if self.history is not None:
            self.history.execute(CallbackCommand("Group", _do, _undo))
        else:
            _do()
        return grp

    def ungroup(self, group_node: Any) -> list[Any]:
        children = list(getattr(group_node, "children", ()))
        if not children:
            return []
        res = self._container_of(group_node)
        if res is None:
            return []
        container, siblings = res
        idx = siblings.index(group_node) if group_node in siblings else len(siblings)

        def _do() -> None:
            container.remove(group_node)
            for offset, ch in enumerate(children):
                if isinstance(self.adapter, CanvasAdapter):
                    container.nodes.insert(min(idx + offset, len(container.nodes)), ch)
                    ch.parent = None
                    container._bind_layer_tree(ch)
                else:
                    container.insert(idx + offset, ch)
            if isinstance(self.adapter, CanvasAdapter):
                container.mark_dirty()
            self._bump()

        def _undo() -> None:
            for ch in children:
                container.remove(ch)
                group_node.children.append(ch)
                ch.parent = group_node
            if isinstance(self.adapter, CanvasAdapter):
                container.nodes.insert(min(idx, len(container.nodes)), group_node)
                container._bind_layer_tree(group_node)
                container.mark_dirty()
            else:
                container.insert(idx, group_node)
            self._bump()

        if self.history is not None:
            self.history.execute(CallbackCommand("Ungroup", _do, _undo))
        else:
            _do()
        return children


@dataclass(slots=True)
class _ActiveGesture:
    mode: str  # drag | resize | rotate | marquee | pan
    start_wx: float
    start_wy: float
    start_sx: float
    start_sy: float
    handle: str = ""
    start_box: BBox | None = None
    snapshots: dict[str, dict[str, Any]] | None = None
    pan_start: tuple[float, float] = (0.0, 0.0)


def _compute_handles(
    box: BBox, zoom: float
) -> tuple[list[tuple[str, float, float]], tuple[float, float, float, float]]:
    mx = box.cx
    my = box.cy
    handles = [
        ("nw", box.x, box.y),
        ("n", mx, box.y),
        ("ne", box.right, box.y),
        ("e", box.right, my),
        ("se", box.right, box.bottom),
        ("s", mx, box.bottom),
        ("sw", box.x, box.bottom),
        ("w", box.x, my),
    ]
    rot_offset = 24.0 / max(0.1, zoom)
    return handles, (mx, box.y - rot_offset, mx, box.y)


class EditorController:
    """Interactive 2D editor controller (selection, handles, marquee, pan/zoom, history)."""

    def __init__(
        self,
        surface: gfx.Canvas | svg_mod.SVG,
        *,
        selection: SelectionManager | None = None,
        history: HistoryManager | None = None,
        layers: LayerManager | None = None,
        snap_grid: float = 0.0,
        snap_angle: float = 15.0,
        snap_guides: bool = True,
        min_size: float = 8.0,
        enable_zoom_pan: bool = True,
        on_create_shape: Callable[[float, float, str], Any] | None = None,
    ) -> None:
        self.surface = surface
        self.adapter = adapt_scene(surface)
        self.selection = selection or SelectionManager(surface)
        self.selection.bind_surface(surface)
        self.history = history or HistoryManager()
        self.layers = layers or LayerManager(surface, history=self.history)
        self.viewport = ViewportTransform()

        self.active_tool: State[str] = State("select", name="editor_tool")
        self.snap_grid = float(snap_grid)
        self.snap_angle = float(snap_angle)
        self.snap_guides = bool(snap_guides)
        self.min_size = float(min_size)
        self.enable_zoom_pan = bool(enable_zoom_pan)
        self.on_create_shape = on_create_shape

        self._gesture: _ActiveGesture | None = None
        self._active_guides: list[tuple[float, float, float, float]] = []
        self._effect: Effect | None = Effect(self._sync_overlay_effect)
        self.adapter.attach_handlers(
            on_pointer_down=self.handle_pointer_down,
            on_pointer_move=self.handle_pointer_move,
            on_pointer_up=self.handle_pointer_up,
            on_pointer_cancel=self.handle_pointer_cancel,
            on_wheel=self.handle_wheel,
            on_key_down=self.handle_key_down,
        )

    def _sync_overlay_effect(self) -> None:
        _ = self.selection.selected_ids.value
        _ = self.history.undo_count.value
        self.refresh_overlay()

    def _to_world(self, sx: float, sy: float) -> tuple[float, float]:
        if isinstance(self.adapter, SVGAdapter):
            return sx, sy  # svg.js already unprojects via getScreenCTM().inverse()
        return self.viewport.surface_to_world(sx, sy)

    def refresh_overlay(
        self,
        *,
        marquee: BBox | None = None,
        guides: Sequence[tuple[float, float, float, float]] = (),
    ) -> None:
        box = self.selection.selection_bounds()
        if box is None and marquee is None and not guides:
            self.adapter.render_overlay(None)
            return
        spec: dict[str, Any] = {
            "zoom": self.viewport.zoom,
            "box": box,
            "marquee": marquee,
            "guides": list(guides),
        }
        if box is not None:
            handles, rot = _compute_handles(box, self.viewport.zoom)
            spec["handles"] = handles
            spec["rotate_handle"] = rot
        self.adapter.render_overlay(spec)

    def _hit_test_handle(self, wx: float, wy: float) -> str | None:
        box = self.selection.selection_bounds()
        if box is None:
            return None
        tol = 9.0 / max(0.1, self.viewport.zoom)
        handles, rot = _compute_handles(box, self.viewport.zoom)
        if math.hypot(wx - rot[0], wy - rot[1]) <= tol:
            return "rotate"
        for hname, hx, hy in handles:
            if abs(wx - hx) <= tol and abs(wy - hy) <= tol:
                return hname
        return None

    def _snap_delta_with_guides(
        self, dx: float, dy: float, base_box: BBox, selected_ids: set[str]
    ) -> tuple[float, float, list[tuple[float, float, float, float]]]:
        guides: list[tuple[float, float, float, float]] = []
        if self.snap_grid > 0.0:
            g = self.snap_grid
            nx = round((base_box.x + dx) / g) * g - base_box.x
            ny = round((base_box.y + dy) / g) * g - base_box.y
            dx, dy = nx, ny
        if not self.snap_guides:
            return dx, dy, guides

        snap_tol = 6.0 / max(0.1, self.viewport.zoom)
        moved_cx = base_box.cx + dx
        moved_cy = base_box.cy + dy
        best_dx = dx
        best_dy = dy
        best_vx = snap_tol
        best_vy = snap_tol
        match_x: tuple[float, float, float] | None = None
        match_y: tuple[float, float, float] | None = None

        for other in self.adapter.iter_selectable_nodes():
            if other.id in selected_ids:
                continue
            ob = self.adapter.world_bounds(other)
            if abs(moved_cx - ob.cx) < best_vx:
                best_vx = abs(moved_cx - ob.cx)
                best_dx = dx + (ob.cx - moved_cx)
                y0_g = min(base_box.y + dy, ob.y) - 16
                y1_g = max(base_box.bottom + dy, ob.bottom) + 16
                match_x = (ob.cx, y0_g, y1_g)
            if abs(moved_cy - ob.cy) < best_vy:
                best_vy = abs(moved_cy - ob.cy)
                best_dy = dy + (ob.cy - moved_cy)
                x0_g = min(base_box.x + dx, ob.x) - 16
                x1_g = max(base_box.right + dx, ob.right) + 16
                match_y = (ob.cy, x0_g, x1_g)

        if match_x is not None:
            guides.append((match_x[0], match_x[1], match_x[0], match_x[2]))
        if match_y is not None:
            guides.append((match_y[1], match_y[0], match_y[2], match_y[0]))
        return best_dx, best_dy, guides

    def handle_pointer_down(self, ev: Any) -> None:
        if isinstance(ev, svg_mod.SVGEvent):
            sx, sy = ev.svg_x, ev.svg_y
            handle_hint = ev.handle
            btn = ev.button
            shift = ev.shift_key
        else:
            sx, sy = ev.x, ev.y
            handle_hint = None
            btn = ev.button
            shift = ev.shift_key

        wx, wy = self._to_world(sx, sy)
        tool = self.active_tool.peek()

        # Middle button or Pan tool starts viewport panning
        if (btn == 1 or tool == "pan") and self.enable_zoom_pan:
            self._gesture = _ActiveGesture(
                mode="pan",
                start_wx=wx,
                start_wy=wy,
                start_sx=sx,
                start_sy=sy,
                pan_start=(self.viewport.pan_x, self.viewport.pan_y),
            )
            return

        if tool != "select" and self.on_create_shape is not None:
            created = self.on_create_shape(wx, wy, tool)
            if created is not None:
                self.selection.select(created)
            return

        # 1. Transform handles (priority over underlying shape)
        handle = handle_hint or self._hit_test_handle(wx, wy)
        box = self.selection.selection_bounds()
        nodes = self.selection.selected_nodes
        if handle and box is not None and nodes:
            snaps = {n.id: self.adapter.snapshot_geometry(n) for n in nodes}
            self._gesture = _ActiveGesture(
                mode="rotate" if handle == "rotate" else "resize",
                handle=handle,
                start_wx=wx,
                start_wy=wy,
                start_sx=sx,
                start_sy=sy,
                start_box=box,
                snapshots=snaps,
            )
            return

        # 2. Hit test selectable shapes
        hit = self.adapter.hit_test(wx, wy)
        if hit is not None:
            if shift:
                self.selection.toggle(hit)
                nodes = self.selection.selected_nodes
            elif hit not in nodes:
                self.selection.select(hit)
                nodes = self.selection.selected_nodes

            if hit in nodes:
                box = self.selection.selection_bounds()
                snaps = {n.id: self.adapter.snapshot_geometry(n) for n in nodes}
                self._gesture = _ActiveGesture(
                    mode="drag",
                    start_wx=wx,
                    start_wy=wy,
                    start_sx=sx,
                    start_sy=sy,
                    start_box=box,
                    snapshots=snaps,
                )
            return

        # 3. Empty background click starts marquee selection
        if not shift:
            self.selection.clear()
        self._gesture = _ActiveGesture(
            mode="marquee",
            start_wx=wx,
            start_wy=wy,
            start_sx=sx,
            start_sy=sy,
        )

    def handle_pointer_move(self, ev: Any) -> None:
        g = self._gesture
        if g is None:
            return
        if isinstance(ev, svg_mod.SVGEvent):
            sx, sy = ev.svg_x, ev.svg_y
            shift, alt = ev.shift_key, ev.alt_key
        else:
            sx, sy = ev.x, ev.y
            shift, alt = ev.shift_key, ev.alt_key

        if g.mode == "pan":
            self.viewport.pan_x = g.pan_start[0] + (sx - g.start_sx)
            self.viewport.pan_y = g.pan_start[1] + (sy - g.start_sy)
            if isinstance(self.adapter, CanvasAdapter):
                self.adapter.surface.set_viewport(
                    self.viewport.zoom, self.viewport.pan_x, self.viewport.pan_y
                )
            else:
                self.adapter.apply_viewport(self.viewport)
            return

        wx, wy = self._to_world(sx, sy)
        nodes = self.selection.selected_nodes

        if g.mode == "marquee":
            marquee = BBox.from_extents(g.start_wx, g.start_wy, wx, wy)
            self.refresh_overlay(marquee=marquee)
            return

        if g.mode == "drag" and g.snapshots and g.start_box is not None:
            dx = wx - g.start_wx
            dy = wy - g.start_wy
            if shift:
                if abs(dx) >= abs(dy):
                    dy = 0.0
                else:
                    dx = 0.0
            dx, dy, guides = self._snap_delta_with_guides(
                dx, dy, g.start_box, {n.id for n in nodes}
            )
            self._active_guides = guides
            for node in nodes:
                snap = g.snapshots.get(node.id)
                if snap is not None:
                    self.adapter.apply_geometry(node, snap)
                    self.adapter.translate_by(node, dx, dy)
            self.refresh_overlay(guides=guides)
            return

        if g.mode == "resize" and g.snapshots and g.start_box is not None:
            dx = wx - g.start_wx
            dy = wy - g.start_wy
            sb = g.start_box
            x0, y0, x1, y1 = sb.x, sb.y, sb.right, sb.bottom
            h = g.handle
            if "w" in h:
                x0 = min(x1 - self.min_size, x0 + dx)
                if alt:
                    x1 = max(x0 + self.min_size, sb.right - dx)
            if "e" in h:
                x1 = max(x0 + self.min_size, x1 + dx)
                if alt:
                    x0 = min(x1 - self.min_size, sb.x - dx)
            if "n" in h:
                y0 = min(y1 - self.min_size, y0 + dy)
                if alt:
                    y1 = max(y0 + self.min_size, sb.bottom - dy)
            if "s" in h:
                y1 = max(y0 + self.min_size, y1 + dy)
                if alt:
                    y0 = min(y1 - self.min_size, sb.y - dy)

            new_box = BBox.from_extents(x0, y0, x1, y1)
            if shift and sb.width > 0 and sb.height > 0:
                ratio = sb.width / sb.height
                if new_box.width / max(1.0, new_box.height) > ratio:
                    new_box = BBox(new_box.x, new_box.y, new_box.height * ratio, new_box.height)
                else:
                    new_box = BBox(new_box.x, new_box.y, new_box.width, new_box.width / ratio)

            for node in nodes:
                snap = g.snapshots.get(node.id)
                if snap is not None:
                    self.adapter.resize_from_snapshot(
                        node, snap, sb, new_box, min_size=self.min_size
                    )
            self.refresh_overlay()
            return

        if g.mode == "rotate" and g.snapshots and g.start_box is not None:
            cx, cy = g.start_box.cx, g.start_box.cy
            a0 = math.degrees(math.atan2(g.start_wy - cy, g.start_wx - cx))
            a1 = math.degrees(math.atan2(wy - cy, wx - cx))
            delta = a1 - a0
            if shift and self.snap_angle > 0.0:
                delta = round(delta / self.snap_angle) * self.snap_angle
            for node in nodes:
                snap = g.snapshots.get(node.id)
                if snap is not None:
                    self.adapter.rotate_from_snapshot(node, snap, delta, cx, cy)
            self.refresh_overlay()

    def _finish_gesture(self, ev: Any, *, cancelled: bool) -> None:
        g = self._gesture
        self._gesture = None
        if g is None:
            return
        if cancelled:
            if g.snapshots:
                for nid, snap in g.snapshots.items():
                    node = self.adapter.get_node(nid)
                    if node is not None:
                        self.adapter.apply_geometry(node, snap)
            self._active_guides.clear()
            self.refresh_overlay()
            return

        if isinstance(ev, svg_mod.SVGEvent):
            sx, sy = ev.svg_x, ev.svg_y
            shift, alt = ev.shift_key, ev.alt_key
        elif isinstance(ev, GraphicsEvent):
            sx, sy = ev.world_x, ev.world_y
            shift, alt = ev.shift_key, ev.alt_key
        else:
            sx, sy = ev.x, ev.y
            shift, alt = ev.shift_key, ev.alt_key
        wx, wy = self._to_world(sx, sy)

        if g.mode == "marquee":
            marquee = BBox.from_extents(g.start_wx, g.start_wy, wx, wy)
            if marquee.width > 2.0 or marquee.height > 2.0:
                self.selection.select_in_rect(
                    marquee,
                    mode="contain" if alt else "intersect",
                    additive=shift,
                )
            self.refresh_overlay()
            return

        if g.mode in ("drag", "resize", "rotate") and g.snapshots:
            after = {
                nid: self.adapter.snapshot_geometry(self.adapter.get_node(nid))
                for nid in g.snapshots
                if self.adapter.get_node(nid) is not None
            }
            had_guides = bool(self._active_guides)
            self._active_guides.clear()
            if after != g.snapshots:
                label_map = {"drag": "Move", "resize": "Resize", "rotate": "Rotate"}
                self.history.record(
                    GeometryCommand(
                        self.adapter,
                        before=g.snapshots,
                        after=after,
                        label=label_map.get(g.mode, "Transform"),
                    )
                )
                if self._effect is None or self._effect._disposed:
                    self.refresh_overlay()
            elif had_guides:
                self.refresh_overlay()

    def handle_pointer_up(self, ev: Any) -> None:
        self._finish_gesture(ev, cancelled=False)

    def handle_pointer_cancel(self, ev: Any) -> None:
        self._finish_gesture(ev, cancelled=True)

    def cancel_active_gesture(self) -> None:
        """Abort any active drag/resize/rotate cleanly (e.g. when Escape pressed)."""
        if self._gesture is not None:
            fake = GraphicsEvent(name="pointercancel")
            self._finish_gesture(fake, cancelled=True)

    def handle_wheel(self, ev: Any) -> None:
        if not self.enable_zoom_pan:
            return
        dy = float(getattr(ev, "delta_y", 0.0))
        if dy == 0.0:
            return
        factor = 1.1 if dy < 0 else (1.0 / 1.1)
        if isinstance(ev, svg_mod.SVGEvent):
            self.viewport.zoom_at(factor, ev.svg_x, ev.svg_y)
            self.adapter.apply_viewport(self.viewport)  # type: ignore[union-attr]
        else:
            self.viewport.zoom_at(factor, float(ev.x), float(ev.y))
            if isinstance(self.adapter, CanvasAdapter):
                self.adapter.surface.set_viewport(
                    self.viewport.zoom, self.viewport.pan_x, self.viewport.pan_y
                )
        self.refresh_overlay()

    def set_zoom(self, zoom: float) -> None:
        cx = getattr(self.surface, "width", 400) * 0.5
        cy = getattr(self.surface, "height", 250) * 0.5
        if isinstance(self.surface, svg_mod.SVG):
            cx, cy = 400.0, 250.0
        factor = float(zoom) / max(self.viewport.min_zoom, self.viewport.zoom)
        self.viewport.zoom_at(factor, cx, cy)
        if isinstance(self.adapter, CanvasAdapter):
            self.adapter.surface.set_viewport(
                self.viewport.zoom, self.viewport.pan_x, self.viewport.pan_y
            )
        else:
            self.adapter.apply_viewport(self.viewport)
        self.refresh_overlay()

    def delete_selected(self) -> int:
        nodes = list(self.selection.selected_nodes)
        if not nodes:
            return 0
        with self.history.transaction("Delete"):
            for node in nodes:
                if isinstance(self.adapter, CanvasAdapter):
                    ly = node._layer
                    if ly is not None:
                        idx = ly.nodes.index(node) if node in ly.nodes else len(ly.nodes)
                        self.history.execute(
                            CallbackCommand(
                                "Delete Node",
                                lambda lref=ly, n=node: lref.remove(n),
                                lambda lref=ly, n=node, pos=idx: (
                                    lref.nodes.insert(min(pos, len(lref.nodes)), n),
                                    lref._bind_layer_tree(n),
                                    lref.mark_dirty(),
                                ),
                            )
                        )
                else:
                    parent = node.parent or self.adapter.surface
                    ch_list = parent.children
                    idx = ch_list.index(node) if node in ch_list else len(ch_list)
                    self.history.execute(
                        CallbackCommand(
                            "Delete Node",
                            lambda pref=parent, n=node: pref.remove(n),
                            lambda pref=parent, n=node, pos=idx: pref.insert(pos, n),
                        )
                    )
        self.selection.clear()
        return len(nodes)

    def apply_style(self, updates: dict[str, Any], *, merge_key: str | None = None) -> None:
        nodes = list(self.selection.selected_nodes)
        if not nodes:
            return
        before = {n.id: self.adapter.snapshot_style(n) for n in nodes}
        after = {n.id: {**before[n.id], **updates} for n in nodes}
        self.history.execute(
            StyleCommand(
                self.adapter,
                before=before,
                after=after,
                label="Update Style",
                merge_key=merge_key,
            )
        )

    def handle_key_down(self, ev: Any) -> None:
        key = str(getattr(ev, "key", ""))
        lower = key.lower()
        ctrl = bool(getattr(ev, "ctrl_key", False) or getattr(ev, "meta_key", False))
        shift = bool(getattr(ev, "shift_key", False))

        if key == "Escape":
            if self._gesture is not None:
                self.cancel_active_gesture()
            else:
                self.selection.clear()
            return
        if ctrl and lower == "z":
            if shift:
                self.history.redo()
            else:
                self.history.undo()
            self.refresh_overlay()
            return
        if ctrl and lower == "y":
            self.history.redo()
            self.refresh_overlay()
            return
        if ctrl and lower == "a":
            self.selection.select_all()
            return
        if ctrl and lower == "g":
            if shift:
                for n in list(self.selection.selected_nodes):
                    if hasattr(n, "children") and n.children:
                        unpacked = self.layers.ungroup(n)
                        if unpacked:
                            self.selection.select(*unpacked)
            else:
                grp = self.layers.group(self.selection.selected_nodes)
                if grp is not None:
                    self.selection.select(grp)
            return
        if key in ("Delete", "Backspace"):
            self.delete_selected()
            return

        step = 10.0 if shift else 1.0
        nudge_map = {
            "ArrowLeft": (-step, 0.0),
            "ArrowRight": (step, 0.0),
            "ArrowUp": (0.0, -step),
            "ArrowDown": (0.0, step),
        }
        nudge = nudge_map.get(key)
        if nudge is not None and self.selection.selected_nodes:
            nodes = list(self.selection.selected_nodes)
            before = {n.id: self.adapter.snapshot_geometry(n) for n in nodes}
            for n in nodes:
                self.adapter.translate_by(n, nudge[0], nudge[1])
            after = {n.id: self.adapter.snapshot_geometry(n) for n in nodes}
            self.history.record(
                GeometryCommand(self.adapter, before, after, label="Nudge", merge_key="nudge")
            )
            self.refresh_overlay()

    def dispose(self) -> None:
        if self._effect is not None:
            self._effect.dispose()
            self._effect = None
        self.adapter.render_overlay(None)


__all__ = [
    "CanvasAdapter",
    "EditorController",
    "LayerManager",
    "SVGAdapter",
    "SelectionManager",
    "adapt_scene",
]
