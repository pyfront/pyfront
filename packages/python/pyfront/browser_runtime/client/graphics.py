"""PyFront-owned 2D Canvas graphics object model, hit testing, and reactive bridge."""

from __future__ import annotations

import inspect
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from .browser import _TRANSPORT
from .components import VNode
from .gfx_core import BBox, GraphicsEvent, Matrix2D, ViewportTransform
from .reactive import Computed, Effect, Scope, State, use_scope

if TYPE_CHECKING:
    from .animation import Animation, animate
    from .gfx_history import CallbackCommand, GeometryCommand, HistoryManager, StyleCommand
    from .gfx_interaction import EditorController, LayerManager, SelectionManager

_NODE_SEQ = 0


def _next_gid(prefix: str = "g") -> str:
    global _NODE_SEQ
    _NODE_SEQ += 1
    return f"{prefix}_{_NODE_SEQ}"


def _is_reactive(val: Any) -> bool:
    return isinstance(val, (State, Computed)) or callable(val)


def _resolve(val: Any) -> Any:
    if isinstance(val, (State, Computed)):
        return val.value
    if callable(val):
        return val()
    return val


@dataclass(frozen=True, slots=True)
class Shadow:
    """Drop shadow parameters for Canvas primitives."""

    color: str = "rgba(0, 0, 0, 0.25)"
    blur: float = 8.0
    offset_x: float = 0.0
    offset_y: float = 4.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "color": self.color,
            "blur": float(self.blur),
            "ox": float(self.offset_x),
            "oy": float(self.offset_y),
        }


@dataclass(frozen=True, slots=True)
class LinearGradient:
    """Linear color gradient defined in local shape coordinates."""

    x0: float
    y0: float
    x1: float
    y1: float
    stops: tuple[tuple[float, str], ...] = ((0.0, "#8B5CF6"), (1.0, "#22C55E"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": "linear",
            "x0": float(self.x0),
            "y0": float(self.y0),
            "x1": float(self.x1),
            "y1": float(self.y1),
            "stops": [[float(pos), str(col)] for pos, col in self.stops],
        }


@dataclass(frozen=True, slots=True)
class RadialGradient:
    """Radial color gradient defined in local shape coordinates."""

    x0: float
    y0: float
    r0: float
    x1: float
    y1: float
    r1: float
    stops: tuple[tuple[float, str], ...] = ((0.0, "#8B5CF6"), (1.0, "#1E1B4B"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": "radial",
            "x0": float(self.x0),
            "y0": float(self.y0),
            "r0": float(self.r0),
            "x1": float(self.x1),
            "y1": float(self.y1),
            "r1": float(self.r1),
            "stops": [[float(pos), str(col)] for pos, col in self.stops],
        }


PaintStyle = (
    str
    | LinearGradient
    | RadialGradient
    | State[Any]
    | Computed[Any]
    | Callable[[], Any]
    | None
)
ReactiveFloat = float | int | State[Any] | Computed[Any] | Callable[[], Any]
ReactiveBool = bool | State[Any] | Computed[Any] | Callable[[], Any]
ReactiveStr = str | State[Any] | Computed[Any] | Callable[[], Any]


def _serialize_paint(paint: Any) -> Any:
    val = _resolve(paint)
    if val is None:
        return None
    if isinstance(val, (LinearGradient, RadialGradient)):
        return val.to_dict()
    return str(val)


@dataclass(slots=True)
class Transform:
    """2D affine transform supporting translation, rotation (degrees), scale, and pivot."""

    tx: float = 0.0
    ty: float = 0.0
    rotation: float = 0.0  # degrees
    scale_x: float = 1.0
    scale_y: float = 1.0
    origin_x: float = 0.0
    origin_y: float = 0.0

    def apply_point(self, x: float, y: float) -> tuple[float, float]:
        lx = (x - self.origin_x) * self.scale_x
        ly = (y - self.origin_y) * self.scale_y
        rad = math.radians(self.rotation)
        c = math.cos(rad)
        s = math.sin(rad)
        rx = lx * c - ly * s + self.origin_x + self.tx
        ry = lx * s + ly * c + self.origin_y + self.ty
        return rx, ry

    def invert_point(self, x: float, y: float) -> tuple[float, float]:
        dx = x - self.tx - self.origin_x
        dy = y - self.ty - self.origin_y
        rad = -math.radians(self.rotation)
        c = math.cos(rad)
        s = math.sin(rad)
        rx = dx * c - dy * s
        ry = dx * s + dy * c
        sx = self.scale_x if abs(self.scale_x) > 1e-9 else 1e-9
        sy = self.scale_y if abs(self.scale_y) > 1e-9 else 1e-9
        return (rx / sx) + self.origin_x, (ry / sy) + self.origin_y

    def to_list(self) -> list[float]:
        return [
            float(self.tx),
            float(self.ty),
            math.radians(float(self.rotation)),
            float(self.scale_x),
            float(self.scale_y),
            float(self.origin_x),
            float(self.origin_y),
        ]


@dataclass(frozen=True, slots=True)
class CanvasPointerEvent:
    """Typed pointer/mouse/touch event emitted in Canvas logical coordinates."""

    name: str
    x: float
    y: float
    button: int = 0
    buttons: int = 0
    pointer_id: int = 1
    pointer_type: str = "mouse"
    shift_key: bool = False
    ctrl_key: bool = False
    alt_key: bool = False
    meta_key: bool = False
    target: GraphicsNode | None = None
    canvas: Canvas | None = None


@dataclass(frozen=True, slots=True)
class CanvasWheelEvent:
    """Typed wheel event over a Canvas."""

    x: float
    y: float
    delta_x: float
    delta_y: float
    ctrl_key: bool = False
    shift_key: bool = False
    target: GraphicsNode | None = None
    canvas: Canvas | None = None


@dataclass(frozen=True, slots=True)
class CanvasKeyEvent:
    """Typed keyboard event when a Canvas has focus."""

    name: str
    key: str
    code: str = ""
    shift_key: bool = False
    ctrl_key: bool = False
    alt_key: bool = False
    meta_key: bool = False
    canvas: Canvas | None = None


class GraphicsNode:
    """Base Python-owned 2D graphics object."""

    kind: str = "node"

    def __init__(
        self,
        *,
        id: str | None = None,
        visible: ReactiveBool = True,
        opacity: ReactiveFloat = 1.0,
        rotation: ReactiveFloat = 0.0,
        scale_x: ReactiveFloat = 1.0,
        scale_y: ReactiveFloat = 1.0,
        tx: ReactiveFloat = 0.0,
        ty: ReactiveFloat = 0.0,
        origin_x: float = 0.0,
        origin_y: float = 0.0,
        blend_mode: str = "source-over",
        shadow: Shadow | None = None,
        clip: GraphicsNode | None = None,
        z_index: int = 0,
        interactive: bool = True,
        locked: bool = False,
        name: str | None = None,
        cursor: str | None = None,
        data: dict[str, Any] | None = None,
        on_pointer_down: Callable[..., Any] | None = None,
        on_pointer_move: Callable[..., Any] | None = None,
        on_pointer_up: Callable[..., Any] | None = None,
        on_pointer_cancel: Callable[..., Any] | None = None,
        on_click: Callable[..., Any] | None = None,
        on_double_click: Callable[..., Any] | None = None,
        on_pointer_enter: Callable[..., Any] | None = None,
        on_pointer_leave: Callable[..., Any] | None = None,
    ) -> None:
        self.id = id or _next_gid(self.kind)
        self.name = name
        self.visible = visible
        self.opacity = opacity
        self.rotation = rotation
        self.scale_x = scale_x
        self.scale_y = scale_y
        self.tx = tx
        self.ty = ty
        self.origin_x = origin_x
        self.origin_y = origin_y
        self.blend_mode = blend_mode
        self.shadow = shadow
        self.clip = clip
        self.z_index = z_index
        self.interactive = interactive
        self.locked = locked
        self.cursor = cursor
        self.data: dict[str, Any] = dict(data) if data else {}
        self.parent: Any = None
        self._layer: Layer | None = None
        self._handlers: dict[str, Callable[..., Any]] = {}
        for ev_name, fn in (
            ("pointerdown", on_pointer_down),
            ("pointermove", on_pointer_move),
            ("pointerup", on_pointer_up),
            ("pointercancel", on_pointer_cancel),
            ("click", on_click),
            ("dblclick", on_double_click),
            ("pointerenter", on_pointer_enter),
            ("pointerleave", on_pointer_leave),
        ):
            if fn is not None:
                self._handlers[ev_name] = fn

    def mark_dirty(self) -> None:
        if self._layer is not None:
            self._layer.mark_dirty()

    def current_transform(self) -> Transform:
        return Transform(
            tx=float(_resolve(self.tx)),
            ty=float(_resolve(self.ty)),
            rotation=float(_resolve(self.rotation)),
            scale_x=float(_resolve(self.scale_x)),
            scale_y=float(_resolve(self.scale_y)),
            origin_x=float(self.origin_x),
            origin_y=float(self.origin_y),
        )

    def local_bounds(self) -> tuple[float, float, float, float]:
        return (0.0, 0.0, 0.0, 0.0)

    def local_matrix(self) -> Matrix2D:
        return Matrix2D.from_trs(
            tx=float(_resolve(self.tx)),
            ty=float(_resolve(self.ty)),
            rotation_deg=float(_resolve(self.rotation)),
            scale_x=float(_resolve(self.scale_x)),
            scale_y=float(_resolve(self.scale_y)),
            origin_x=float(self.origin_x),
            origin_y=float(self.origin_y),
        )

    def parent_world_matrix(self) -> Matrix2D:
        mat = Matrix2D.identity()
        chain: list[GraphicsNode] = []
        cur = self.parent
        while isinstance(cur, GraphicsNode):
            chain.append(cur)
            cur = cur.parent
        for ancestor in reversed(chain):
            mat = mat.multiply(ancestor.local_matrix())
        return mat

    def world_matrix(self) -> Matrix2D:
        return self.parent_world_matrix().multiply(self.local_matrix())

    def world_bounds(self) -> tuple[float, float, float, float]:
        x0, y0, x1, y1 = self.local_bounds()
        if self.parent is None and (
            self.rotation == 0.0
            and self.scale_x == 1.0
            and self.scale_y == 1.0
            and self.origin_x == 0.0
            and self.origin_y == 0.0
        ):
            tx = float(_resolve(self.tx))
            ty = float(_resolve(self.ty))
            return (x0 + tx, y0 + ty, x1 + tx, y1 + ty)
        bb = BBox.from_extents(x0, y0, x1, y1).transformed(self.world_matrix())
        return (bb.x, bb.y, bb.right, bb.bottom)

    def _has_reactive_geometry(self) -> bool:
        for attr in ("tx", "ty", "rotation", "scale_x", "scale_y", "x", "y", "width", "height"):
            if hasattr(self, attr) and _is_reactive(getattr(self, attr)):
                return True
        return False

    def contains_local_point(self, lx: float, ly: float) -> bool:
        x0, y0, x1, y1 = self.local_bounds()
        return x0 <= lx <= x1 and y0 <= ly <= y1

    def hit_test(
        self, px: float, py: float, *, skip_locked: bool = False
    ) -> GraphicsNode | None:
        if (
            (skip_locked and self.locked)
            or not self.interactive
            or not bool(_resolve(self.visible))
        ):
            return None
        if (
            self.rotation == 0.0
            and self.scale_x == 1.0
            and self.scale_y == 1.0
            and self.origin_x == 0.0
            and self.origin_y == 0.0
        ):
            lx = px - (self.tx if isinstance(self.tx, (int, float)) else float(_resolve(self.tx)))
            ly = py - (self.ty if isinstance(self.ty, (int, float)) else float(_resolve(self.ty)))
            return self if self.contains_local_point(lx, ly) else None
        tr = self.current_transform()
        lx, ly = tr.invert_point(px, py)
        return self if self.contains_local_point(lx, ly) else None

    def _base_cmd(self) -> dict[str, Any]:
        cmd: dict[str, Any] = {
            "id": self.id,
            "cmd": self.kind,
            "opacity": float(_resolve(self.opacity)),
        }
        tr = self.current_transform()
        if (
            tr.tx != 0.0
            or tr.ty != 0.0
            or tr.rotation != 0.0
            or tr.scale_x != 1.0
            or tr.scale_y != 1.0
        ):
            cmd["transform"] = tr.to_list()
        if self.blend_mode != "source-over":
            cmd["blend"] = self.blend_mode
        if self.shadow is not None:
            cmd["shadow"] = self.shadow.to_dict()
        if self.clip is not None:
            cmd["clip"] = self.clip.to_command()
        return cmd

    def to_command(self) -> dict[str, Any] | None:
        if not bool(_resolve(self.visible)):
            return None
        return self._base_cmd()


class Rect(GraphicsNode):
    """Axis-aligned or rounded rectangle shape."""

    kind = "rect"

    def __init__(
        self,
        x: ReactiveFloat = 0.0,
        y: ReactiveFloat = 0.0,
        width: ReactiveFloat = 100.0,
        height: ReactiveFloat = 100.0,
        *,
        radius: ReactiveFloat = 0.0,
        fill: PaintStyle = None,
        stroke: PaintStyle = None,
        stroke_width: ReactiveFloat = 1.0,
        dash: Sequence[float] = (),
        **base_kwargs: Any,
    ) -> None:
        super().__init__(**base_kwargs)
        self.x = x
        self.y = y
        self.width = width
        self.height = height
        self.radius = radius
        self.fill = fill
        self.stroke = stroke
        self.stroke_width = stroke_width
        self.dash = tuple(float(d) for d in dash)

    def local_bounds(self) -> tuple[float, float, float, float]:
        x = float(_resolve(self.x))
        y = float(_resolve(self.y))
        w = float(_resolve(self.width))
        h = float(_resolve(self.height))
        return (min(x, x + w), min(y, y + h), max(x, x + w), max(y, y + h))

    def to_command(self) -> dict[str, Any] | None:
        cmd = super().to_command()
        if cmd is None:
            return None
        cmd.update(
            {
                "x": float(_resolve(self.x)),
                "y": float(_resolve(self.y)),
                "w": float(_resolve(self.width)),
                "h": float(_resolve(self.height)),
                "r": float(_resolve(self.radius)),
                "fill": _serialize_paint(self.fill),
                "stroke": _serialize_paint(self.stroke),
                "sw": float(_resolve(self.stroke_width)),
            }
        )
        if self.dash:
            cmd["dash"] = list(self.dash)
        return cmd


class Circle(GraphicsNode):
    """Circle centered at `(x, y)` with `radius`."""

    kind = "circle"

    def __init__(
        self,
        x: ReactiveFloat = 0.0,
        y: ReactiveFloat = 0.0,
        radius: ReactiveFloat = 50.0,
        *,
        fill: PaintStyle = None,
        stroke: PaintStyle = None,
        stroke_width: ReactiveFloat = 1.0,
        **base_kwargs: Any,
    ) -> None:
        super().__init__(**base_kwargs)
        self.x = x
        self.y = y
        self.radius = radius
        self.fill = fill
        self.stroke = stroke
        self.stroke_width = stroke_width

    def local_bounds(self) -> tuple[float, float, float, float]:
        cx = float(_resolve(self.x))
        cy = float(_resolve(self.y))
        r = abs(float(_resolve(self.radius)))
        return (cx - r, cy - r, cx + r, cy + r)

    def contains_local_point(self, lx: float, ly: float) -> bool:
        cx = float(_resolve(self.x))
        cy = float(_resolve(self.y))
        r = abs(float(_resolve(self.radius))) + (
            float(_resolve(self.stroke_width)) * 0.5 if self.stroke else 0.0
        )
        return ((lx - cx) ** 2 + (ly - cy) ** 2) <= (r * r)

    def to_command(self) -> dict[str, Any] | None:
        cmd = super().to_command()
        if cmd is None:
            return None
        cmd.update(
            {
                "x": float(_resolve(self.x)),
                "y": float(_resolve(self.y)),
                "r": float(_resolve(self.radius)),
                "fill": _serialize_paint(self.fill),
                "stroke": _serialize_paint(self.stroke),
                "sw": float(_resolve(self.stroke_width)),
            }
        )
        return cmd


class Ellipse(GraphicsNode):
    """Ellipse centered at `(x, y)` with radii `(radius_x, radius_y)`."""

    kind = "ellipse"

    def __init__(
        self,
        x: ReactiveFloat = 0.0,
        y: ReactiveFloat = 0.0,
        radius_x: ReactiveFloat = 60.0,
        radius_y: ReactiveFloat = 40.0,
        *,
        fill: PaintStyle = None,
        stroke: PaintStyle = None,
        stroke_width: ReactiveFloat = 1.0,
        **base_kwargs: Any,
    ) -> None:
        super().__init__(**base_kwargs)
        self.x = x
        self.y = y
        self.radius_x = radius_x
        self.radius_y = radius_y
        self.fill = fill
        self.stroke = stroke
        self.stroke_width = stroke_width

    def local_bounds(self) -> tuple[float, float, float, float]:
        cx = float(_resolve(self.x))
        cy = float(_resolve(self.y))
        rx = abs(float(_resolve(self.radius_x)))
        ry = abs(float(_resolve(self.radius_y)))
        return (cx - rx, cy - ry, cx + rx, cy + ry)

    def contains_local_point(self, lx: float, ly: float) -> bool:
        cx = float(_resolve(self.x))
        cy = float(_resolve(self.y))
        rx = max(1e-6, abs(float(_resolve(self.radius_x))))
        ry = max(1e-6, abs(float(_resolve(self.radius_y))))
        return (((lx - cx) / rx) ** 2 + ((ly - cy) / ry) ** 2) <= 1.0

    def to_command(self) -> dict[str, Any] | None:
        cmd = super().to_command()
        if cmd is None:
            return None
        cmd.update(
            {
                "x": float(_resolve(self.x)),
                "y": float(_resolve(self.y)),
                "rx": float(_resolve(self.radius_x)),
                "ry": float(_resolve(self.radius_y)),
                "fill": _serialize_paint(self.fill),
                "stroke": _serialize_paint(self.stroke),
                "sw": float(_resolve(self.stroke_width)),
            }
        )
        return cmd


def _point_to_segment_dist(
    px: float, py: float, x1: float, y1: float, x2: float, y2: float
) -> float:
    dx = x2 - x1
    dy = y2 - y1
    seg_len2 = dx * dx + dy * dy
    if seg_len2 <= 1e-12:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / seg_len2))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


class Line(GraphicsNode):
    """Straight line segment from `(x1, y1)` to `(x2, y2)`."""

    kind = "line"

    def __init__(
        self,
        x1: ReactiveFloat = 0.0,
        y1: ReactiveFloat = 0.0,
        x2: ReactiveFloat = 100.0,
        y2: ReactiveFloat = 100.0,
        *,
        stroke: PaintStyle = "#111827",
        stroke_width: ReactiveFloat = 2.0,
        line_cap: str = "round",
        dash: Sequence[float] = (),
        **base_kwargs: Any,
    ) -> None:
        super().__init__(**base_kwargs)
        self.x1 = x1
        self.y1 = y1
        self.x2 = x2
        self.y2 = y2
        self.stroke = stroke
        self.stroke_width = stroke_width
        self.line_cap = line_cap
        self.dash = tuple(float(d) for d in dash)

    def local_bounds(self) -> tuple[float, float, float, float]:
        x1, y1 = float(_resolve(self.x1)), float(_resolve(self.y1))
        x2, y2 = float(_resolve(self.x2)), float(_resolve(self.y2))
        pad = max(2.0, float(_resolve(self.stroke_width)) * 0.5)
        return (min(x1, x2) - pad, min(y1, y2) - pad, max(x1, x2) + pad, max(y1, y2) + pad)

    def contains_local_point(self, lx: float, ly: float) -> bool:
        x1, y1 = float(_resolve(self.x1)), float(_resolve(self.y1))
        x2, y2 = float(_resolve(self.x2)), float(_resolve(self.y2))
        tol = max(4.0, float(_resolve(self.stroke_width)) * 0.5 + 2.0)
        return _point_to_segment_dist(lx, ly, x1, y1, x2, y2) <= tol

    def to_command(self) -> dict[str, Any] | None:
        cmd = super().to_command()
        if cmd is None:
            return None
        cmd.update(
            {
                "x1": float(_resolve(self.x1)),
                "y1": float(_resolve(self.y1)),
                "x2": float(_resolve(self.x2)),
                "y2": float(_resolve(self.y2)),
                "stroke": _serialize_paint(self.stroke),
                "sw": float(_resolve(self.stroke_width)),
                "cap": self.line_cap,
            }
        )
        if self.dash:
            cmd["dash"] = list(self.dash)
        return cmd


class Polyline(GraphicsNode):
    """Connected open or closed multi-segment point path."""

    kind = "polyline"

    def __init__(
        self,
        points: Sequence[tuple[float, float]] | State[Any] | Callable[[], Any] = (),
        *,
        closed: bool = False,
        fill: PaintStyle = None,
        stroke: PaintStyle = "#111827",
        stroke_width: ReactiveFloat = 2.0,
        line_cap: str = "round",
        line_join: str = "round",
        **base_kwargs: Any,
    ) -> None:
        super().__init__(**base_kwargs)
        self.points = points
        self.closed = closed
        self.fill = fill
        self.stroke = stroke
        self.stroke_width = stroke_width
        self.line_cap = line_cap
        self.line_join = line_join

    def _pts(self) -> list[tuple[float, float]]:
        raw = _resolve(self.points) or ()
        return [(float(p[0]), float(p[1])) for p in raw]

    def local_bounds(self) -> tuple[float, float, float, float]:
        pts = self._pts()
        if not pts:
            return (0.0, 0.0, 0.0, 0.0)
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        return (min(xs), min(ys), max(xs), max(ys))

    def contains_local_point(self, lx: float, ly: float) -> bool:
        pts = self._pts()
        if len(pts) < 2:
            return False
        if self.closed and self.fill is not None:
            # Ray casting point-in-polygon
            inside = False
            n = len(pts)
            j = n - 1
            for i in range(n):
                xi, yi = pts[i]
                xj, yj = pts[j]
                if ((yi > ly) != (yj > ly)) and (
                    lx < (xj - xi) * (ly - yi) / ((yj - yi) or 1e-12) + xi
                ):
                    inside = not inside
                j = i
            if inside:
                return True
        tol = max(4.0, float(_resolve(self.stroke_width)) * 0.5 + 2.0)
        for idx in range(len(pts) - 1):
            if _point_to_segment_dist(lx, ly, *pts[idx], *pts[idx + 1]) <= tol:
                return True
        if self.closed and len(pts) >= 3:
            return _point_to_segment_dist(lx, ly, *pts[-1], *pts[0]) <= tol
        return False

    def to_command(self) -> dict[str, Any] | None:
        cmd = super().to_command()
        if cmd is None:
            return None
        pts = self._pts()
        cmd.update(
            {
                "pts": [[x, y] for x, y in pts],
                "closed": self.closed,
                "fill": _serialize_paint(self.fill),
                "stroke": _serialize_paint(self.stroke),
                "sw": float(_resolve(self.stroke_width)),
                "cap": self.line_cap,
                "join": self.line_join,
            }
        )
        return cmd


class Polygon(Polyline):
    """Closed polygon shape built from `(x, y)` vertices."""

    def __init__(
        self,
        points: Sequence[tuple[float, float]] | State[Any] | Callable[[], Any] = (),
        *,
        fill: PaintStyle = "#8B5CF6",
        stroke: PaintStyle = None,
        stroke_width: ReactiveFloat = 1.0,
        **base_kwargs: Any,
    ) -> None:
        super().__init__(
            points,
            closed=True,
            fill=fill,
            stroke=stroke,
            stroke_width=stroke_width,
            **base_kwargs,
        )


class Path(GraphicsNode):
    """Vector path supporting SVG path strings (`d`) or imperative Bezier/arc commands."""

    kind = "path"

    def __init__(
        self,
        d: ReactiveStr | None = None,
        *,
        fill: PaintStyle = None,
        stroke: PaintStyle = None,
        stroke_width: ReactiveFloat = 1.5,
        line_cap: str = "round",
        line_join: str = "round",
        **base_kwargs: Any,
    ) -> None:
        super().__init__(**base_kwargs)
        self.d = d
        self.fill = fill
        self.stroke = stroke
        self.stroke_width = stroke_width
        self.line_cap = line_cap
        self.line_join = line_join
        self._segments: list[list[Any]] = []

    def move_to(self, x: float, y: float) -> Path:
        self._segments.append(["M", float(x), float(y)])
        self.mark_dirty()
        return self

    def line_to(self, x: float, y: float) -> Path:
        self._segments.append(["L", float(x), float(y)])
        self.mark_dirty()
        return self

    def bezier_to(
        self, cp1x: float, cp1y: float, cp2x: float, cp2y: float, x: float, y: float
    ) -> Path:
        self._segments.append(
            ["C", float(cp1x), float(cp1y), float(cp2x), float(cp2y), float(x), float(y)]
        )
        self.mark_dirty()
        return self

    def quadratic_to(self, cpx: float, cpy: float, x: float, y: float) -> Path:
        self._segments.append(["Q", float(cpx), float(cpy), float(x), float(y)])
        self.mark_dirty()
        return self

    def arc(
        self,
        x: float,
        y: float,
        radius: float,
        start_angle: float,
        end_angle: float,
        anticlockwise: bool = False,
    ) -> Path:
        self._segments.append(
            [
                "A",
                float(x),
                float(y),
                float(radius),
                float(start_angle),
                float(end_angle),
                bool(anticlockwise),
            ]
        )
        self.mark_dirty()
        return self

    def close(self) -> Path:
        self._segments.append(["Z"])
        self.mark_dirty()
        return self

    def local_bounds(self) -> tuple[float, float, float, float]:
        xs: list[float] = []
        ys: list[float] = []
        for seg in self._segments:
            op = seg[0]
            if op in ("M", "L"):
                xs.append(float(seg[1]))
                ys.append(float(seg[2]))
            elif op == "Q":
                xs.extend([float(seg[1]), float(seg[3])])
                ys.extend([float(seg[2]), float(seg[4])])
            elif op == "C":
                xs.extend([float(seg[1]), float(seg[3]), float(seg[5])])
                ys.extend([float(seg[2]), float(seg[4]), float(seg[6])])
            elif op == "A":
                cx, cy, r = float(seg[1]), float(seg[2]), float(seg[3])
                xs.extend([cx - r, cx + r])
                ys.extend([cy - r, cy + r])
        if xs and ys:
            return (min(xs), min(ys), max(xs), max(ys))
        return (0.0, 0.0, 100.0, 100.0)

    def to_command(self) -> dict[str, Any] | None:
        cmd = super().to_command()
        if cmd is None:
            return None
        d_val = _resolve(self.d) if self.d is not None else None
        cmd.update(
            {
                "d": str(d_val) if d_val is not None else None,
                "segs": list(self._segments),
                "fill": _serialize_paint(self.fill),
                "stroke": _serialize_paint(self.stroke),
                "sw": float(_resolve(self.stroke_width)),
                "cap": self.line_cap,
                "join": self.line_join,
            }
        )
        return cmd


class Text(GraphicsNode):
    """Canvas 2D text primitive."""

    kind = "text"

    def __init__(
        self,
        text: ReactiveStr = "",
        x: ReactiveFloat = 0.0,
        y: ReactiveFloat = 0.0,
        *,
        font_size: int = 16,
        font_family: str = "system-ui, -apple-system, sans-serif",
        font_weight: str = "normal",
        color: PaintStyle = "#111827",
        stroke: PaintStyle = None,
        stroke_width: ReactiveFloat = 1.0,
        align: str = "left",
        baseline: str = "alphabetic",
        max_width: float | None = None,
        **base_kwargs: Any,
    ) -> None:
        super().__init__(**base_kwargs)
        self.text = text
        self.x = x
        self.y = y
        self.font_size = font_size
        self.font_family = font_family
        self.font_weight = font_weight
        self.color = color
        self.stroke = stroke
        self.stroke_width = stroke_width
        self.align = align
        self.baseline = baseline
        self.max_width = max_width

    def local_bounds(self) -> tuple[float, float, float, float]:
        x = float(_resolve(self.x))
        y = float(_resolve(self.y))
        txt = str(_resolve(self.text) or "")
        approx_w = max(10.0, len(txt) * self.font_size * 0.58)
        return (x, y - self.font_size, x + approx_w, y + self.font_size * 0.3)

    def to_command(self) -> dict[str, Any] | None:
        cmd = super().to_command()
        if cmd is None:
            return None
        cmd.update(
            {
                "text": str(_resolve(self.text) or ""),
                "x": float(_resolve(self.x)),
                "y": float(_resolve(self.y)),
                "font": f"{self.font_weight} {int(self.font_size)}px {self.font_family}",
                "fill": _serialize_paint(self.color),
                "stroke": _serialize_paint(self.stroke),
                "sw": float(_resolve(self.stroke_width)),
                "align": self.align,
                "baseline": self.baseline,
                "mw": self.max_width,
            }
        )
        return cmd


class Image(GraphicsNode):
    """Raster image rendered onto Canvas by URL or data URI."""

    kind = "image"

    def __init__(
        self,
        src: ReactiveStr,
        x: ReactiveFloat = 0.0,
        y: ReactiveFloat = 0.0,
        width: ReactiveFloat | None = None,
        height: ReactiveFloat | None = None,
        **base_kwargs: Any,
    ) -> None:
        super().__init__(**base_kwargs)
        self.src = src
        self.x = x
        self.y = y
        self.width = width
        self.height = height

    def local_bounds(self) -> tuple[float, float, float, float]:
        x = float(_resolve(self.x))
        y = float(_resolve(self.y))
        w = float(_resolve(self.width)) if self.width is not None else 100.0
        h = float(_resolve(self.height)) if self.height is not None else 100.0
        return (x, y, x + w, y + h)

    def to_command(self) -> dict[str, Any] | None:
        cmd = super().to_command()
        if cmd is None:
            return None
        cmd.update(
            {
                "src": str(_resolve(self.src) or ""),
                "x": float(_resolve(self.x)),
                "y": float(_resolve(self.y)),
                "w": float(_resolve(self.width)) if self.width is not None else None,
                "h": float(_resolve(self.height)) if self.height is not None else None,
            }
        )
        return cmd


class Group(GraphicsNode):
    """Hierarchical Canvas transform and clipping group."""

    kind = "group"

    def __init__(self, *children: GraphicsNode, **base_kwargs: Any) -> None:
        super().__init__(**base_kwargs)
        self.children: list[GraphicsNode] = list(children)
        for ch in self.children:
            ch.parent = self

    def add(self, *nodes: GraphicsNode) -> GraphicsNode | None:
        last: GraphicsNode | None = None
        for node in nodes:
            self.children.append(node)
            node.parent = self
            node._layer = self._layer
            last = node
        self.mark_dirty()
        return last

    def remove(self, node_or_id: GraphicsNode | str) -> bool:
        tid = node_or_id.id if isinstance(node_or_id, GraphicsNode) else str(node_or_id)
        for idx, ch in enumerate(self.children):
            if ch.id == tid:
                self.children.pop(idx)
                ch.parent = None
                ch._layer = None
                self.mark_dirty()
                return True
        return False

    def local_bounds(self) -> tuple[float, float, float, float]:
        boxes = [
            BBox.from_extents(*ch.local_bounds()).transformed(ch.local_matrix())
            for ch in self.children
        ]
        u = BBox.union_all(boxes)
        return (u.x, u.y, u.right, u.bottom) if u is not None else (0.0, 0.0, 0.0, 0.0)

    def hit_test(
        self, px: float, py: float, *, skip_locked: bool = False
    ) -> GraphicsNode | None:
        if (
            (skip_locked and self.locked)
            or not self.interactive
            or not bool(_resolve(self.visible))
        ):
            return None
        tr = self.current_transform()
        lx, ly = tr.invert_point(px, py)
        for child in reversed(sorted(self.children, key=lambda c: c.z_index)):
            hit = child.hit_test(lx, ly, skip_locked=skip_locked)
            if hit is not None:
                return hit
        return None

    def to_command(self) -> dict[str, Any] | None:
        cmd = super().to_command()
        if cmd is None:
            return None
        child_cmds: list[dict[str, Any]] = []
        for child in sorted(self.children, key=lambda c: c.z_index):
            c_cmd = child.to_command()
            if c_cmd is not None:
                child_cmds.append(c_cmd)
        cmd["children"] = child_cmds
        return cmd


class BulkRects(GraphicsNode):
    """High-throughput batched rectangles (`N` up to 50,000+ without per-shape dicts)."""

    kind = "bulk_rects"

    def __init__(
        self,
        rects: Sequence[tuple[float, float, float, float, int]],
        palette: Sequence[str] = ("#8B5CF6", "#22C55E", "#38BDF8", "#F59E0B"),
        **base_kwargs: Any,
    ) -> None:
        super().__init__(interactive=False, **base_kwargs)
        self.rects = list(rects)
        self.palette = list(palette)
        flat: list[float] = []
        append = flat.extend
        for x, y, w, h, cidx in self.rects:
            append((float(x), float(y), float(w), float(h), float(cidx)))
        self._cached_flat = flat

    def to_command(self) -> dict[str, Any] | None:
        cmd = super().to_command()
        if cmd is None:
            return None
        cmd["palette"] = self.palette
        cmd["data"] = self._cached_flat
        return cmd


class Layer:
    """Retained Canvas drawing layer supporting per-layer offscreen caching and spatial indexing."""

    _SPATIAL_CELL = 64.0
    _SPATIAL_THRESHOLD = 64

    def __init__(
        self,
        name: str = "default",
        *,
        visible: ReactiveBool = True,
        opacity: ReactiveFloat = 1.0,
        cache: bool = True,
        locked: bool = False,
        world_space: bool = True,
    ) -> None:
        self.id = _next_gid("layer")
        self.name = name
        self.visible = visible
        self.opacity = opacity
        self.cache = cache
        self.locked = locked
        self.world_space = world_space
        self.nodes: list[GraphicsNode] = []
        self._dirty = True
        self._sort_dirty = True
        self._spatial_dirty = True
        self._sorted_nodes_cache: list[GraphicsNode] = []
        self._spatial_buckets: dict[tuple[int, int], list[tuple[int, GraphicsNode]]] = {}
        self._dynamic_hit_nodes: list[tuple[int, GraphicsNode]] = []
        self._canvas: Canvas | None = None
        self._version: State[int] = State(0, name=f"layer_v_{self.id}")

    def mark_dirty(self) -> None:
        self._dirty = True
        self._sort_dirty = True
        self._spatial_dirty = True
        self._version.set(self._version.peek() + 1)

    def _ordered_nodes(self) -> list[GraphicsNode]:
        if self._sort_dirty:
            self._sorted_nodes_cache = sorted(self.nodes, key=lambda n: n.z_index)
            self._sort_dirty = False
        return self._sorted_nodes_cache

    def _ensure_spatial_index(self) -> None:
        if not self._spatial_dirty:
            return
        ordered = self._ordered_nodes()
        buckets: dict[tuple[int, int], list[tuple[int, GraphicsNode]]] = {}
        dyn: list[tuple[int, GraphicsNode]] = []
        cell = self._SPATIAL_CELL
        # Store in reverse paint order (topmost z-order first per bucket)
        n_total = len(ordered)
        for rank in range(n_total - 1, -1, -1):
            node = ordered[rank]
            if not node.interactive:
                continue
            if node._has_reactive_geometry() or isinstance(node, Group):
                dyn.append((rank, node))
                continue
            x0, y0, x1, y1 = node.world_bounds()
            gx0 = int(math.floor(x0 / cell))
            gx1 = int(math.floor(x1 / cell))
            gy0 = int(math.floor(y0 / cell))
            gy1 = int(math.floor(y1 / cell))
            # Avoid blowing up huge full-canvas backgrounds into thousands of cells
            if (gx1 - gx0 + 1) * (gy1 - gy0 + 1) > 64:
                dyn.append((rank, node))
                continue
            for gx in range(gx0, gx1 + 1):
                for gy in range(gy0, gy1 + 1):
                    buckets.setdefault((gx, gy), []).append((rank, node))
        self._spatial_buckets = buckets
        self._dynamic_hit_nodes = dyn
        self._spatial_dirty = False

    def add(self, *nodes: GraphicsNode) -> GraphicsNode | None:
        last: GraphicsNode | None = None
        for node in nodes:
            self.nodes.append(node)
            node.parent = None
            self._bind_layer_tree(node)
            last = node
        self.mark_dirty()
        return last

    def _bind_layer_tree(self, node: GraphicsNode) -> None:
        node._layer = self
        if isinstance(node, Group):
            for ch in node.children:
                ch.parent = node
                self._bind_layer_tree(ch)

    def remove(self, node_or_id: GraphicsNode | str) -> bool:
        target_id = node_or_id.id if isinstance(node_or_id, GraphicsNode) else str(node_or_id)
        for idx, node in enumerate(self.nodes):
            if node.id == target_id:
                self.nodes.pop(idx)
                node.parent = None
                node._layer = None
                self.mark_dirty()
                return True
        return False

    def clear(self) -> None:
        for node in self.nodes:
            node.parent = None
            node._layer = None
        self.nodes.clear()
        self.mark_dirty()

    def hit_test(
        self, px: float, py: float, *, skip_locked: bool = False
    ) -> GraphicsNode | None:
        if not bool(_resolve(self.visible)):
            return None
        ordered = self._ordered_nodes()
        if len(ordered) < self._SPATIAL_THRESHOLD:
            for node in reversed(ordered):
                hit = node.hit_test(px, py, skip_locked=skip_locked)
                if hit is not None:
                    return hit
            return None

        self._ensure_spatial_index()
        cell = self._SPATIAL_CELL
        key = (int(math.floor(px / cell)), int(math.floor(py / cell)))
        static_cands = self._spatial_buckets.get(key, ())
        if not self._dynamic_hit_nodes:
            for _, node in static_cands:
                hit = node.hit_test(px, py, skip_locked=skip_locked)
                if hit is not None:
                    return hit
            return None
        merged = sorted(
            (*static_cands, *self._dynamic_hit_nodes),
            key=lambda pair: pair[0],
            reverse=True,
        )
        for _, node in merged:
            hit = node.hit_test(px, py, skip_locked=skip_locked)
            if hit is not None:
                return hit
        return None

    def serialize(self, *, force: bool = False) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "id": self.id,
            "visible": bool(_resolve(self.visible)),
            "opacity": float(_resolve(self.opacity)),
            "cache": self.cache,
            "world_space": self.world_space,
            "dirty": bool(self._dirty or force),
        }
        if self._dirty or force:
            cmds: list[dict[str, Any]] = []
            for node in self._ordered_nodes():
                cmd = node.to_command()
                if cmd is not None:
                    cmds.append(cmd)
            payload["commands"] = cmds
            self._dirty = False
        return payload


class Canvas:
    """PyFront-owned 2D Canvas component managing Python scenes, layers, and events."""

    def __init__(
        self,
        *nodes: GraphicsNode,
        width: int = 800,
        height: int = 500,
        background: ReactiveStr | None = None,
        high_dpi: bool = True,
        responsive: bool = False,
        pointer_throttle_ms: int = 16,
        class_name: str | None = None,
        style: dict[str, str | int | float] | None = None,
        test_id: str | None = None,
        key: str | None = None,
    ) -> None:
        self.width = int(width)
        self.height = int(height)
        self.background = background
        self.high_dpi = high_dpi
        self.responsive = responsive
        self.pointer_throttle_ms = max(0, int(pointer_throttle_ms))
        self.class_name = class_name
        self.style = style
        self.test_id = test_id
        self.key = key

        self._default_layer = Layer("default")
        self._default_layer._canvas = self
        self.layers: list[Layer] = [self._default_layer]
        for node in nodes:
            self._default_layer.add(node)

        self._canvas_handlers: dict[str, Callable[..., Any]] = {}
        self._hovered_node: GraphicsNode | None = None
        self._batch_depth = 0
        self._needs_sync = False
        self._on_sync_cb: Callable[[dict[str, Any]], None] | None = None
        self._mounted_node_id: str | None = None
        self.viewport_zoom: float = 1.0
        self.viewport_pan_x: float = 0.0
        self.viewport_pan_y: float = 0.0
        self._reactive_version: State[int] = State(0, name=f"canvas_v_{self._default_layer.id}")
        self._layers_version: State[int] = State(0, name=f"canvas_lv_{self._default_layer.id}")

    def add_layer(
        self,
        name: str,
        *,
        visible: ReactiveBool = True,
        opacity: ReactiveFloat = 1.0,
        cache: bool = True,
        locked: bool = False,
        world_space: bool = True,
    ) -> Layer:
        layer = Layer(
            name,
            visible=visible,
            opacity=opacity,
            cache=cache,
            locked=locked,
            world_space=world_space,
        )
        layer._canvas = self
        self.layers.append(layer)
        self._layers_version.set(self._layers_version.peek() + 1)
        return layer

    def set_viewport(self, zoom: float = 1.0, pan_x: float = 0.0, pan_y: float = 0.0) -> None:
        self.viewport_zoom = float(zoom)
        self.viewport_pan_x = float(pan_x)
        self.viewport_pan_y = float(pan_y)
        self._layers_version.set(self._layers_version.peek() + 1)

    def find_node(self, node_id: str) -> GraphicsNode | None:
        def _search(nodes: Sequence[GraphicsNode]) -> GraphicsNode | None:
            for n in nodes:
                if n.id == node_id:
                    return n
                if isinstance(n, Group):
                    found = _search(n.children)
                    if found is not None:
                        return found
            return None

        for ly in self.layers:
            hit = _search(ly.nodes)
            if hit is not None:
                return hit
        return None

    def layer(self, name: str) -> Layer | None:
        return next((ly for ly in self.layers if ly.name == name), None)

    def add(self, *nodes: GraphicsNode) -> GraphicsNode | None:
        last: GraphicsNode | None = None
        for node in nodes:
            last = self._default_layer.add(node)
        return last

    def remove(self, node_or_id: GraphicsNode | str) -> bool:
        return any(ly.remove(node_or_id) for ly in self.layers)

    def clear(self) -> None:
        for ly in self.layers:
            ly.clear()

    def draw_rect(self, x: float, y: float, w: float, h: float, **kwargs: Any) -> Rect:
        r = Rect(x, y, w, h, **kwargs)
        self.add(r)
        return r

    def draw_circle(self, x: float, y: float, radius: float, **kwargs: Any) -> Circle:
        c = Circle(x, y, radius, **kwargs)
        self.add(c)
        return c

    def draw_line(self, x1: float, y1: float, x2: float, y2: float, **kwargs: Any) -> Line:
        ln = Line(x1, y1, x2, y2, **kwargs)
        self.add(ln)
        return ln

    def draw_text(self, text: str, x: float, y: float, **kwargs: Any) -> Text:
        t = Text(text, x, y, **kwargs)
        self.add(t)
        return t

    def hit_test(self, x: float, y: float) -> GraphicsNode | None:
        for ly in reversed(self.layers):
            hit = ly.hit_test(x, y)
            if hit is not None:
                return hit
        return None

    # Canvas-level typed event registration
    def on_pointer_down(self, fn: Callable[..., Any]) -> Callable[..., Any]:
        self._canvas_handlers["pointerdown"] = fn
        return fn

    def on_pointer_move(self, fn: Callable[..., Any]) -> Callable[..., Any]:
        self._canvas_handlers["pointermove"] = fn
        return fn

    def on_pointer_up(self, fn: Callable[..., Any]) -> Callable[..., Any]:
        self._canvas_handlers["pointerup"] = fn
        return fn

    def on_pointer_cancel(self, fn: Callable[..., Any]) -> Callable[..., Any]:
        self._canvas_handlers["pointercancel"] = fn
        return fn

    def on_click(self, fn: Callable[..., Any]) -> Callable[..., Any]:
        self._canvas_handlers["click"] = fn
        return fn

    def on_double_click(self, fn: Callable[..., Any]) -> Callable[..., Any]:
        self._canvas_handlers["dblclick"] = fn
        return fn

    def on_wheel(self, fn: Callable[..., Any]) -> Callable[..., Any]:
        self._canvas_handlers["wheel"] = fn
        return fn

    def on_key_down(self, fn: Callable[..., Any]) -> Callable[..., Any]:
        self._canvas_handlers["keydown"] = fn
        return fn

    def _schedule_sync(self) -> None:
        if self._batch_depth > 0:
            self._needs_sync = True
            return
        self._reactive_version.set(self._reactive_version.peek() + 1)

    def flush(self, *, force_all: bool = False) -> dict[str, Any]:
        bg = _resolve(self.background) if self.background is not None else None
        return {
            "width": self.width,
            "height": self.height,
            "background": str(bg) if bg is not None else None,
            "high_dpi": self.high_dpi,
            "responsive": self.responsive,
            "throttle_ms": self.pointer_throttle_ms,
            "viewport": {
                "zoom": self.viewport_zoom,
                "pan_x": self.viewport_pan_x,
                "pan_y": self.viewport_pan_y,
            },
            "layers": [ly.serialize(force=force_all) for ly in self.layers],
        }

    def _invoke(self, fn: Callable[..., Any], event: Any) -> None:
        sig = inspect.signature(fn)
        pos = [
            p
            for p in sig.parameters.values()
            if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD, p.VAR_POSITIONAL)
        ]
        res = fn() if not pos else fn(event)
        if inspect.isawaitable(res):
            import asyncio

            asyncio.ensure_future(res)

    def handle_raw_event(self, payload: dict[str, Any]) -> None:
        ev_name = str(payload.get("name", ""))
        if ev_name == "wheel":
            x, y = float(payload.get("x", 0.0)), float(payload.get("y", 0.0))
            hit = self.hit_test(x, y)
            fn = self._canvas_handlers.get("wheel")
            if fn is not None:
                self._invoke(
                    fn,
                    CanvasWheelEvent(
                        x=x,
                        y=y,
                        delta_x=float(payload.get("delta_x", 0.0)),
                        delta_y=float(payload.get("delta_y", 0.0)),
                        ctrl_key=bool(payload.get("ctrl_key", False)),
                        shift_key=bool(payload.get("shift_key", False)),
                        target=hit,
                        canvas=self,
                    ),
                )
            return

        if ev_name == "keydown":
            fn = self._canvas_handlers.get("keydown")
            if fn is not None:
                self._invoke(
                    fn,
                    CanvasKeyEvent(
                        name="keydown",
                        key=str(payload.get("key", "")),
                        code=str(payload.get("code", "")),
                        shift_key=bool(payload.get("shift_key", False)),
                        ctrl_key=bool(payload.get("ctrl_key", False)),
                        alt_key=bool(payload.get("alt_key", False)),
                        meta_key=bool(payload.get("meta_key", False)),
                        canvas=self,
                    ),
                )
            return

        x, y = float(payload.get("x", 0.0)), float(payload.get("y", 0.0))
        hit = None if ev_name == "pointerleave" else self.hit_test(x, y)
        ev = CanvasPointerEvent(
            name=ev_name,
            x=x,
            y=y,
            button=int(payload.get("button", 0)),
            buttons=int(payload.get("buttons", 0)),
            pointer_id=int(payload.get("pointer_id", 1)),
            pointer_type=str(payload.get("pointer_type", "mouse")),
            shift_key=bool(payload.get("shift_key", False)),
            ctrl_key=bool(payload.get("ctrl_key", False)),
            alt_key=bool(payload.get("alt_key", False)),
            meta_key=bool(payload.get("meta_key", False)),
            target=hit,
            canvas=self,
        )

        # Synthesize shape pointerenter/pointerleave transitions in Python
        if ev_name in ("pointermove", "pointerleave") and hit is not self._hovered_node:
            prev = self._hovered_node
            self._hovered_node = hit
            if prev is not None and "pointerleave" in prev._handlers:
                self._invoke(
                    prev._handlers["pointerleave"],
                    CanvasPointerEvent(
                        name="pointerleave",
                        x=x,
                        y=y,
                        target=prev,
                        canvas=self,
                    ),
                )
            if hit is not None and "pointerenter" in hit._handlers:
                self._invoke(
                    hit._handlers["pointerenter"],
                    CanvasPointerEvent(
                        name="pointerenter",
                        x=x,
                        y=y,
                        target=hit,
                        canvas=self,
                    ),
                )

        if hit is not None and ev_name in hit._handlers:
            self._invoke(hit._handlers[ev_name], ev)
        canvas_fn = self._canvas_handlers.get(ev_name)
        if canvas_fn is not None:
            self._invoke(canvas_fn, ev)

    async def to_data_url(self, mime_type: str = "image/png", quality: float = 0.92) -> str:
        """Export current Canvas image as a base64 data URL (PNG/WebP/JPEG)."""
        if not self._mounted_node_id:
            raise RuntimeError("Canvas must be mounted before exporting.")
        res = await _TRANSPORT.call(
            "canvas", "to_data_url", self._mounted_node_id, mime_type, float(quality)
        )
        return str(res or "")

    async def export_png(self, filename: str = "canvas.png") -> None:
        """Download current Canvas backing pixels as a PNG file."""
        if not self._mounted_node_id:
            raise RuntimeError("Canvas must be mounted before exporting.")
        await _TRANSPORT.call("canvas", "download_png", self._mounted_node_id, filename)

    def _bind_reactive_to_scope(
        self,
        node_id: str,
        scope: Scope,
        emit_render: Callable[[dict[str, Any]], None],
    ) -> dict[str, Any]:
        self._mounted_node_id = node_id
        layer_cache: dict[str, dict[str, Any]] = {}
        mounted = False

        def _base_scene(dirty_ids: set[str]) -> dict[str, Any]:
            bg = _resolve(self.background) if self.background is not None else None
            out_layers: list[dict[str, Any]] = []
            for ly in self.layers:
                entry = layer_cache.get(ly.id)
                if entry is None:
                    entry = ly.serialize(force=True)
                    layer_cache[ly.id] = entry
                if ly.id in dirty_ids:
                    out_layers.append(entry)
                else:
                    out_layers.append(
                        {
                            "id": ly.id,
                            "visible": bool(entry.get("visible", True)),
                            "opacity": float(entry.get("opacity", 1.0)),
                            "cache": bool(entry.get("cache", True)),
                            "world_space": ly.world_space,
                            "dirty": False,
                        }
                    )
            return {
                "width": self.width,
                "height": self.height,
                "background": str(bg) if bg is not None else None,
                "high_dpi": self.high_dpi,
                "responsive": self.responsive,
                "throttle_ms": self.pointer_throttle_ms,
                "viewport": {
                    "zoom": self.viewport_zoom,
                    "pan_x": self.viewport_pan_x,
                    "pan_y": self.viewport_pan_y,
                },
                "layers": out_layers,
            }

        def _watch_layer(layer_ref: Layer) -> None:
            _ = layer_ref._version.value
            layer_cache[layer_ref.id] = layer_ref.serialize(force=True)
            if mounted:
                emit_render(_base_scene({layer_ref.id}))

        watched_layer_ids: set[str] = set()

        def _watch_structure() -> None:
            _ = self._layers_version.value
            _ = self.background() if callable(self.background) else (
                self.background.value if isinstance(self.background, (State, Computed)) else None
            )
            for ly in self.layers:
                if ly.id not in watched_layer_ids:
                    watched_layer_ids.add(ly.id)
                    with use_scope(scope):
                        Effect(lambda ref=ly: _watch_layer(ref))
            if mounted:
                emit_render(_base_scene({ly.id for ly in self.layers if ly._dirty}))

        with use_scope(scope):
            Effect(_watch_structure)

        initial_payload = _base_scene({ly.id for ly in self.layers})
        mounted = True

        def _cleanup() -> None:
            if self._mounted_node_id == node_id:
                self._mounted_node_id = None

        scope.on_cleanup(_cleanup)
        return initial_payload

    def to_vnode(self) -> VNode:
        """Convert this `Canvas` into a PyFront `VNode` component."""
        props: dict[str, Any] = {
            "_canvas": self,
            "width": self.width,
            "height": self.height,
            "responsive": self.responsive,
        }
        if self.class_name is not None:
            props["class_name"] = self.class_name
        if self.style is not None:
            props["style"] = self.style
        if self.test_id is not None:
            props["test_id"] = self.test_id
        return VNode(type="Canvas", props=props, key=self.key)


def display(target: Canvas | VNode | Any) -> VNode:
    """Wrap or convert a PyFront graphic/Canvas into a mountable `VNode`."""
    if isinstance(target, VNode):
        return target
    if hasattr(target, "to_vnode"):
        return target.to_vnode()
    raise TypeError(f"Unsupported display target: {type(target).__name__}")


__all__ = [
    "Animation",
    "BBox",
    "BulkRects",
    "CallbackCommand",
    "Canvas",
    "CanvasKeyEvent",
    "CanvasPointerEvent",
    "CanvasWheelEvent",
    "Circle",
    "EditorController",
    "Ellipse",
    "GeometryCommand",
    "GraphicsEvent",
    "GraphicsNode",
    "Group",
    "HistoryManager",
    "Image",
    "Layer",
    "LayerManager",
    "Line",
    "LinearGradient",
    "Matrix2D",
    "Path",
    "Polygon",
    "Polyline",
    "RadialGradient",
    "Rect",
    "SelectionManager",
    "Shadow",
    "StyleCommand",
    "Text",
    "Transform",
    "ViewportTransform",
    "animate",
    "display",
]


_H3_LAZY: dict[str, tuple[str, str]] = {
    "Animation": (".animation", "Animation"),
    "animate": (".animation", "animate"),
    "BBox": (".gfx_core", "BBox"),
    "Matrix2D": (".gfx_core", "Matrix2D"),
    "ViewportTransform": (".gfx_core", "ViewportTransform"),
    "GraphicsEvent": (".gfx_core", "GraphicsEvent"),
    "EditorController": (".gfx_interaction", "EditorController"),
    "LayerManager": (".gfx_interaction", "LayerManager"),
    "SelectionManager": (".gfx_interaction", "SelectionManager"),
    "CallbackCommand": (".gfx_history", "CallbackCommand"),
    "GeometryCommand": (".gfx_history", "GeometryCommand"),
    "StyleCommand": (".gfx_history", "StyleCommand"),
    "HistoryManager": (".gfx_history", "HistoryManager"),
}


def __getattr__(name: str) -> Any:
    target = _H3_LAZY.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    import importlib

    mod_name, attr_name = target
    mod = importlib.import_module(mod_name, __package__)
    val = getattr(mod, attr_name)
    globals()[name] = val
    return val
