"""H3.0 Shared Graphics Identity, Bounds, 2D Affine Matrices, and Coordinate Spaces.

Provides a unified Python-owned geometric & hierarchical core shared across
PyFront's Canvas (`pyfront.graphics`) and native SVG (`pyfront.svg`) engines
without merging their separate rendering pipelines.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable


@dataclass(frozen=True, slots=True)
class Matrix2D:
    """2D affine transformation matrix `[a c e; b d f; 0 0 1]`."""

    a: float = 1.0
    b: float = 0.0
    c: float = 0.0
    d: float = 1.0
    e: float = 0.0
    f: float = 0.0

    @classmethod
    def identity(cls) -> Matrix2D:
        return cls()

    @classmethod
    def translate(cls, tx: float, ty: float) -> Matrix2D:
        return cls(1.0, 0.0, 0.0, 1.0, float(tx), float(ty))

    @classmethod
    def scale(cls, sx: float, sy: float | None = None) -> Matrix2D:
        xs = float(sx)
        ys = xs if sy is None else float(sy)
        return cls(xs, 0.0, 0.0, ys, 0.0, 0.0)

    @classmethod
    def rotate(cls, degrees: float, cx: float = 0.0, cy: float = 0.0) -> Matrix2D:
        rad = math.radians(float(degrees))
        cos_a = math.cos(rad)
        sin_a = math.sin(rad)
        if cx == 0.0 and cy == 0.0:
            return cls(cos_a, sin_a, -sin_a, cos_a, 0.0, 0.0)
        return cls.translate(cx, cy).multiply(
            cls(cos_a, sin_a, -sin_a, cos_a, 0.0, 0.0)
        ).multiply(cls.translate(-cx, -cy))

    @classmethod
    def from_trs(
        cls,
        tx: float = 0.0,
        ty: float = 0.0,
        rotation_deg: float = 0.0,
        scale_x: float = 1.0,
        scale_y: float = 1.0,
        origin_x: float = 0.0,
        origin_y: float = 0.0,
    ) -> Matrix2D:
        rad = math.radians(float(rotation_deg))
        cos_a = math.cos(rad)
        sin_a = math.sin(rad)
        # M = T(tx + ox, ty + oy) * R(deg) * S(sx, sy) * T(-ox, -oy)
        a = cos_a * float(scale_x)
        b = sin_a * float(scale_x)
        c = -sin_a * float(scale_y)
        d = cos_a * float(scale_y)
        ox = float(origin_x)
        oy = float(origin_y)
        e = float(tx) + ox - (a * ox + c * oy)
        f = float(ty) + oy - (b * ox + d * oy)
        return cls(a, b, c, d, e, f)

    def multiply(self, other: Matrix2D) -> Matrix2D:
        return Matrix2D(
            a=self.a * other.a + self.c * other.b,
            b=self.b * other.a + self.d * other.b,
            c=self.a * other.c + self.c * other.d,
            d=self.b * other.c + self.d * other.d,
            e=self.a * other.e + self.c * other.f + self.e,
            f=self.b * other.e + self.d * other.f + self.f,
        )

    def determinant(self) -> float:
        return self.a * self.d - self.b * self.c

    def inverse(self) -> Matrix2D:
        det = self.determinant()
        if abs(det) <= 1e-12:
            raise ZeroDivisionError("Matrix2D is singular and cannot be inverted.")
        inv_det = 1.0 / det
        return Matrix2D(
            a=self.d * inv_det,
            b=-self.b * inv_det,
            c=-self.c * inv_det,
            d=self.a * inv_det,
            e=(self.c * self.f - self.d * self.e) * inv_det,
            f=(self.b * self.e - self.a * self.f) * inv_det,
        )

    def apply_point(self, x: float, y: float) -> tuple[float, float]:
        fx, fy = float(x), float(y)
        return (self.a * fx + self.c * fy + self.e, self.b * fx + self.d * fy + self.f)

    def invert_point(self, x: float, y: float) -> tuple[float, float]:
        return self.inverse().apply_point(x, y)

    def is_identity(self) -> bool:
        return (
            abs(self.a - 1.0) < 1e-9
            and abs(self.b) < 1e-9
            and abs(self.c) < 1e-9
            and abs(self.d - 1.0) < 1e-9
            and abs(self.e) < 1e-9
            and abs(self.f) < 1e-9
        )

    def to_svg_str(self) -> str:
        return f"matrix({self.a:g}, {self.b:g}, {self.c:g}, {self.d:g}, {self.e:g}, {self.f:g})"


@dataclass(frozen=True, slots=True)
class BBox:
    """Axis-aligned 2D bounding box `(x, y, width, height)` in a defined coordinate space."""

    x: float
    y: float
    width: float
    height: float

    @classmethod
    def from_extents(cls, x0: float, y0: float, x1: float, y1: float) -> BBox:
        lx0, lx1 = min(float(x0), float(x1)), max(float(x0), float(x1))
        ly0, ly1 = min(float(y0), float(y1)), max(float(y0), float(y1))
        return cls(lx0, ly0, lx1 - lx0, ly1 - ly0)

    @classmethod
    def union_all(cls, boxes: Iterable[BBox]) -> BBox | None:
        items = list(boxes)
        if not items:
            return None
        x0 = min(b.x for b in items)
        y0 = min(b.y for b in items)
        x1 = max(b.right for b in items)
        y1 = max(b.bottom for b in items)
        return cls(x0, y0, x1 - x0, y1 - y0)

    @property
    def right(self) -> float:
        return self.x + self.width

    @property
    def bottom(self) -> float:
        return self.y + self.height

    @property
    def cx(self) -> float:
        return self.x + self.width * 0.5

    @property
    def cy(self) -> float:
        return self.y + self.height * 0.5

    @property
    def is_empty(self) -> bool:
        return self.width <= 0.0 and self.height <= 0.0

    def contains_point(self, px: float, py: float, *, tolerance: float = 0.0) -> bool:
        return (
            (self.x - tolerance) <= px <= (self.right + tolerance)
            and (self.y - tolerance) <= py <= (self.bottom + tolerance)
        )

    def intersects(self, other: BBox) -> bool:
        return (
            self.x <= other.right
            and self.right >= other.x
            and self.y <= other.bottom
            and self.bottom >= other.y
        )

    def contains_box(self, other: BBox) -> bool:
        return (
            other.x >= self.x
            and other.right <= self.right
            and other.y >= self.y
            and other.bottom <= self.bottom
        )

    def transformed(self, matrix: Matrix2D) -> BBox:
        if matrix.is_identity():
            return self
        corners = (
            matrix.apply_point(self.x, self.y),
            matrix.apply_point(self.right, self.y),
            matrix.apply_point(self.right, self.bottom),
            matrix.apply_point(self.x, self.bottom),
        )
        xs = [p[0] for p in corners]
        ys = [p[1] for p in corners]
        return BBox.from_extents(min(xs), min(ys), max(xs), max(ys))

    def padded(self, margin: float) -> BBox:
        return BBox(
            self.x - margin,
            self.y - margin,
            self.width + margin * 2.0,
            self.height + margin * 2.0,
        )


@dataclass(slots=True)
class ViewportTransform:
    """Maps between browser surface coordinates (Canvas/SVG viewBox) and world space."""

    zoom: float = 1.0
    pan_x: float = 0.0
    pan_y: float = 0.0
    min_zoom: float = 0.1
    max_zoom: float = 16.0

    def to_matrix(self) -> Matrix2D:
        z = max(self.min_zoom, min(self.max_zoom, float(self.zoom)))
        return Matrix2D(a=z, b=0.0, c=0.0, d=z, e=float(self.pan_x), f=float(self.pan_y))

    def surface_to_world(self, sx: float, sy: float) -> tuple[float, float]:
        z = max(self.min_zoom, min(self.max_zoom, float(self.zoom)))
        return ((float(sx) - self.pan_x) / z, (float(sy) - self.pan_y) / z)

    def world_to_surface(self, wx: float, wy: float) -> tuple[float, float]:
        z = max(self.min_zoom, min(self.max_zoom, float(self.zoom)))
        return (float(wx) * z + self.pan_x, float(wy) * z + self.pan_y)

    def zoom_at(self, factor: float, anchor_sx: float, anchor_sy: float) -> None:
        wx, wy = self.surface_to_world(anchor_sx, anchor_sy)
        next_zoom = max(self.min_zoom, min(self.max_zoom, self.zoom * float(factor)))
        self.zoom = next_zoom
        self.pan_x = float(anchor_sx) - wx * next_zoom
        self.pan_y = float(anchor_sy) - wy * next_zoom

    def client_to_surface(
        self,
        client_x: float,
        client_y: float,
        rect_left: float,
        rect_top: float,
        rect_width: float,
        rect_height: float,
        logical_width: float,
        logical_height: float,
    ) -> tuple[float, float]:
        scale_x = (logical_width / rect_width) if rect_width > 0 else 1.0
        scale_y = (logical_height / rect_height) if rect_height > 0 else 1.0
        return ((client_x - rect_left) * scale_x, (client_y - rect_top) * scale_y)


@dataclass(slots=True)
class GraphicsEvent:
    """Unified typed interaction event across Canvas and SVG surfaces."""

    name: str
    target_id: str | None = None
    target: Any = None
    current_target: Any = None
    local_x: float = 0.0
    local_y: float = 0.0
    world_x: float = 0.0
    world_y: float = 0.0
    screen_x: float = 0.0
    screen_y: float = 0.0
    delta_x: float = 0.0
    delta_y: float = 0.0
    pointer_type: str = "mouse"
    button: int = 0
    buttons: int = 0
    shift_key: bool = False
    ctrl_key: bool = False
    alt_key: bool = False
    meta_key: bool = False
    key: str = ""
    code: str = ""
    timestamp: float = 0.0
    _stop: bool = field(default=False, repr=False)

    def stop_propagation(self) -> None:
        self._stop = True

    @property
    def propagation_stopped(self) -> bool:
        return self._stop


@runtime_checkable
class InteractiveGraphicsNode(Protocol):
    """Protocol implemented by both Canvas `GraphicsNode` and SVG `SVGNode`."""

    id: str
    locked: bool


class SceneAdapter(Protocol):
    """Backend-neutral adapter interface used by Selection, Transform, Layer, and History."""

    @property
    def backend_name(self) -> str: ...

    def get_node(self, node_id: str) -> Any | None: ...

    def iter_selectable_nodes(self) -> Iterator[Any]: ...

    def is_visible(self, node: Any) -> bool: ...

    def is_locked(self, node: Any) -> bool: ...

    def set_locked(self, node: Any, locked: bool) -> None: ...

    def local_bounds(self, node: Any) -> BBox: ...

    def parent_world_matrix(self, node: Any) -> Matrix2D: ...

    def node_local_matrix(self, node: Any) -> Matrix2D: ...

    def world_bounds(self, node: Any) -> BBox: ...

    def hit_test(self, world_x: float, world_y: float) -> Any | None: ...

    def query_rect(
        self, rect: BBox, *, mode: str = "intersect"
    ) -> list[Any]: ...

    def snapshot_geometry(self, node: Any) -> dict[str, Any]: ...

    def apply_geometry(self, node: Any, state_dict: dict[str, Any]) -> None: ...

    def translate_by(self, node: Any, dx: float, dy: float) -> None: ...

    def snapshot_style(self, node: Any) -> dict[str, Any]: ...

    def apply_style(self, node: Any, style_dict: dict[str, Any]) -> None: ...

    def render_overlay(self, overlay_spec: dict[str, Any] | None) -> None: ...

    def attach_handlers(
        self,
        *,
        on_pointer_down: Any,
        on_pointer_move: Any,
        on_pointer_up: Any,
        on_pointer_cancel: Any,
        on_wheel: Any,
        on_key_down: Any,
    ) -> None: ...


__all__ = [
    "BBox",
    "GraphicsEvent",
    "InteractiveGraphicsNode",
    "Matrix2D",
    "SceneAdapter",
    "ViewportTransform",
]
