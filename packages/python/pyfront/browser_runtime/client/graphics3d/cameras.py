"""Python-Owned 3D Cameras (`PerspectiveCamera`, `OrthographicCamera`) & Framing Helpers."""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from ..reactive import Computed, Effect, State, use_scope
from .math3d import Vector3, _finite

if TYPE_CHECKING:
    from .core import Object3D, View3D

_CAM_SEQ = 0


def _next_cam_id() -> str:
    global _CAM_SEQ
    _CAM_SEQ += 1
    return f"cam_{_CAM_SEQ}"


def _is_reactive(val: Any) -> bool:
    return isinstance(val, (State, Computed)) or callable(val)


def _resolve(val: Any) -> Any:
    if hasattr(val, "value"):
        return val.value
    return val() if callable(val) else val


def _vec3_tuple(
    val: Vector3 | Sequence[float | int], name: str = "vector"
) -> tuple[float, float, float]:
    return Vector3.coerce(val, name).to_tuple()


class _Camera3D:
    """Shared Python-owned camera base with reactive binding & incremental sync."""

    kind: str = "perspective"

    def __init__(
        self,
        *,
        near: float = 0.1,
        far: float = 1000.0,
        zoom: Any = 1.0,
        position: Any = (4.0, 3.0, 5.0),
        target: Any = (0.0, 0.0, 0.0),
        up: Any = (0.0, 1.0, 0.0),
        id: str | None = None,
    ) -> None:
        self.id = id or _next_cam_id()
        n = _finite(near, "near")
        f = _finite(far, "far")
        if n <= 0.0 or f <= n:
            raise ValueError("Camera requires 0 < near < far.")
        self._near = n
        self._far = f
        self._zoom = zoom if _is_reactive(zoom) else self._val_zoom(zoom)
        self._position = position if _is_reactive(position) else _vec3_tuple(position, "position")
        self._target = target if _is_reactive(target) else _vec3_tuple(target, "target")
        self._up = _vec3_tuple(up, "up")
        self._owners: list[View3D] = []

    @staticmethod
    def _val_zoom(val: Any) -> float:
        z = _finite(val, "zoom")
        if z <= 0.0:
            raise ValueError(f"Camera zoom must be positive, got {val!r}")
        return z

    def _emit_cam(self, payload: dict[str, Any]) -> None:
        msg = {"op": "update_camera", **payload}
        for v in list(self._owners):
            v._emit_op(msg)

    def _sync_from_browser(self, *, position: Sequence[float] | None = None,
                           target: Sequence[float] | None = None,
                           zoom: float | None = None) -> None:
        if position is not None and not _is_reactive(self._position):
            self._position = (float(position[0]), float(position[1]), float(position[2]))
        if target is not None and not _is_reactive(self._target):
            self._target = (float(target[0]), float(target[1]), float(target[2]))
        if zoom is not None and not _is_reactive(self._zoom):
            self._zoom = max(1e-4, float(zoom))

    @property
    def position(self) -> tuple[float, float, float]:
        return _vec3_tuple(_resolve(self._position), "position")

    @position.setter
    def position(self, val: Vector3 | Sequence[float | int]) -> None:
        vec = _vec3_tuple(val, "position")
        if not _is_reactive(self._position) and vec == self._position:
            return
        self._position = vec
        self._emit_cam({"position": list(vec)})

    @property
    def target(self) -> tuple[float, float, float]:
        return _vec3_tuple(_resolve(self._target), "target")

    @target.setter
    def target(self, val: Vector3 | Sequence[float | int]) -> None:
        vec = _vec3_tuple(val, "target")
        if not _is_reactive(self._target) and vec == self._target:
            return
        self._target = vec
        self._emit_cam({"target": list(vec)})

    def look_at(self, target: Vector3 | Sequence[float | int]) -> None:
        self.target = target

    @property
    def up(self) -> tuple[float, float, float]:
        return self._up

    @up.setter
    def up(self, val: Vector3 | Sequence[float | int]) -> None:
        vec = _vec3_tuple(val, "up")
        if vec == self._up:
            return
        self._up = vec
        self._emit_cam({"up": list(vec)})

    @property
    def zoom(self) -> float:
        return self._val_zoom(_resolve(self._zoom))

    @zoom.setter
    def zoom(self, val: float) -> None:
        z = self._val_zoom(val)
        if not _is_reactive(self._zoom) and z == self._zoom:
            return
        self._zoom = z
        self._emit_cam({"zoom": z})

    @property
    def near(self) -> float:
        return self._near

    @near.setter
    def near(self, val: float) -> None:
        n = _finite(val, "near")
        if n <= 0.0 or self._far <= n:
            raise ValueError("Camera requires 0 < near < far.")
        if n == self._near:
            return
        self._near = n
        self._emit_cam({"near": n})

    @property
    def far(self) -> float:
        return self._far

    @far.setter
    def far(self, val: float) -> None:
        f = _finite(val, "far")
        if f <= self._near:
            raise ValueError("Camera requires far > near.")
        if f == self._far:
            return
        self._far = f
        self._emit_cam({"far": f})

    def _extra_reactive_fields(self) -> dict[str, Any]:
        return {}

    def _bind_reactive(self, view: View3D, scope: Any) -> None:
        fields: dict[str, Any] = {
            "position": self._position,
            "target": self._target,
            "zoom": self._zoom,
            **self._extra_reactive_fields(),
        }
        with use_scope(scope):
            for cname, cval in fields.items():
                if _is_reactive(cval):
                    first = True

                    def _watch_cam(k: str = cname, src: Any = cval) -> None:
                        nonlocal first
                        raw = _resolve(src)
                        if k in ("position", "target", "up"):
                            val: Any = list(_vec3_tuple(raw, k))
                        elif k == "fov":
                            val = max(1.0, min(175.0, _finite(raw, "fov")))
                        elif k == "zoom":
                            val = self._val_zoom(raw)
                        else:
                            val = _finite(raw, k)
                        if first:
                            first = False
                            return
                        view._emit_op({"op": "update_camera", k: val})

                    Effect(_watch_cam)

    def to_spec(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "near": self._near,
            "far": self._far,
            "zoom": self.zoom,
            "position": list(self.position),
            "target": list(self.target),
            "up": list(self._up),
        }


class PerspectiveCamera(_Camera3D):
    """Perspective projection camera owned by PyFront."""

    kind = "perspective"

    def __init__(
        self,
        *,
        fov: Any = 45.0,
        near: float = 0.1,
        far: float = 1000.0,
        zoom: Any = 1.0,
        position: Any = (4.0, 3.0, 5.0),
        target: Any = (0.0, 0.0, 0.0),
        up: Any = (0.0, 1.0, 0.0),
        id: str | None = None,
    ) -> None:
        super().__init__(
            near=near,
            far=far,
            zoom=zoom,
            position=position,
            target=target,
            up=up,
            id=id,
        )
        self._fov = fov if _is_reactive(fov) else self._val_fov(fov)

    @staticmethod
    def _val_fov(val: Any) -> float:
        f = _finite(val, "fov")
        if f <= 0.0 or f >= 180.0:
            raise ValueError(f"PerspectiveCamera fov must be in (0, 180), got {val!r}")
        return f

    @property
    def fov(self) -> float:
        return self._val_fov(_resolve(self._fov))

    @fov.setter
    def fov(self, val: float) -> None:
        f = self._val_fov(val)
        if not _is_reactive(self._fov) and f == self._fov:
            return
        self._fov = f
        self._emit_cam({"fov": f})

    def frame_bounds(
        self,
        box_min: Vector3 | Sequence[float | int],
        box_max: Vector3 | Sequence[float | int],
        *,
        padding: float = 1.35,
    ) -> None:
        """Position and aim the camera cleanly around an axis-aligned bounding box."""
        bmin = Vector3.coerce(box_min, "box_min")
        bmax = Vector3.coerce(box_max, "box_max")
        center = (bmin + bmax) * 0.5
        radius = max(0.25, (bmax - bmin).length() * 0.5)
        view_dir = Vector3.coerce(self.position) - Vector3.coerce(self.target)
        if view_dir.length() < 1e-6:
            view_dir = Vector3(0.6, 0.45, 1.0)
        view_dir = view_dir.normalize()
        half_fov = math.radians(max(1.0, self.fov)) * 0.5
        dist = (radius * float(padding)) / max(1e-3, math.sin(half_fov))
        next_pos = center + view_dir * dist
        self.target = center
        self.position = next_pos

    def fit_object(self, obj: Object3D, *, padding: float = 1.35) -> None:
        """Frame a scene-graph object using its local geometry or transform origin."""
        wp = obj.world_position()
        geom = getattr(obj, "geometry", None)
        if geom is not None:
            bb = geom.get_bounding_box()
            ws = obj.world_scale()
            bmin = (
                wp.x + bb.min.x * abs(ws.x),
                wp.y + bb.min.y * abs(ws.y),
                wp.z + bb.min.z * abs(ws.z),
            )
            bmax = (
                wp.x + bb.max.x * abs(ws.x),
                wp.y + bb.max.y * abs(ws.y),
                wp.z + bb.max.z * abs(ws.z),
            )
        else:
            bmin = (wp.x - 1.0, wp.y - 1.0, wp.z - 1.0)
            bmax = (wp.x + 1.0, wp.y + 1.0, wp.z + 1.0)
        self.frame_bounds(bmin, bmax, padding=padding)

    def _extra_reactive_fields(self) -> dict[str, Any]:
        return {"fov": self._fov}

    def to_spec(self) -> dict[str, Any]:
        spec = super().to_spec()
        spec["fov"] = self.fov
        return spec


class OrthographicCamera(_Camera3D):
    """Orthographic parallel-projection camera with optional responsive aspect adaptation."""

    kind = "orthographic"

    def __init__(
        self,
        *,
        left: float | None = None,
        right: float | None = None,
        top: float | None = None,
        bottom: float | None = None,
        frustum_height: Any = 8.0,
        auto_aspect: bool = True,
        near: float = 0.1,
        far: float = 1000.0,
        zoom: Any = 1.0,
        position: Any = (6.0, 6.0, 6.0),
        target: Any = (0.0, 0.0, 0.0),
        up: Any = (0.0, 1.0, 0.0),
        id: str | None = None,
    ) -> None:
        super().__init__(
            near=near,
            far=far,
            zoom=zoom,
            position=position,
            target=target,
            up=up,
            id=id,
        )
        fh = _finite(frustum_height, "frustum_height")
        if fh <= 0.0:
            raise ValueError(f"frustum_height must be positive, got {frustum_height!r}")
        self._frustum_height = fh
        self._auto_aspect = bool(auto_aspect)
        half_h = fh * 0.5
        self._top = _finite(top, "top") if top is not None else half_h
        self._bottom = _finite(bottom, "bottom") if bottom is not None else -half_h
        self._right = _finite(right, "right") if right is not None else half_h * 1.6
        self._left = _finite(left, "left") if left is not None else -half_h * 1.6
        if self._right <= self._left or self._top <= self._bottom:
            raise ValueError("OrthographicCamera requires right > left and top > bottom.")
        if any(v is not None for v in (left, right, top, bottom)):
            self._auto_aspect = bool(auto_aspect) if left is None and right is None else False

    @property
    def frustum_height(self) -> float:
        return self._frustum_height

    @frustum_height.setter
    def frustum_height(self, val: float) -> None:
        fh = _finite(val, "frustum_height")
        if fh <= 0.0:
            raise ValueError("frustum_height must be positive.")
        if fh == self._frustum_height:
            return
        self._frustum_height = fh
        half_h = fh * 0.5
        self._top = half_h
        self._bottom = -half_h
        self._auto_aspect = True
        self._emit_cam({"frustum_height": fh, "top": self._top, "bottom": self._bottom})

    @property
    def left(self) -> float:
        return self._left

    @left.setter
    def left(self, val: float) -> None:
        v = _finite(val, "left")
        if v >= self._right:
            raise ValueError("left must be < right.")
        self._left = v
        self._auto_aspect = False
        self._emit_cam({"left": v, "auto_aspect": False})

    @property
    def right(self) -> float:
        return self._right

    @right.setter
    def right(self, val: float) -> None:
        v = _finite(val, "right")
        if v <= self._left:
            raise ValueError("right must be > left.")
        self._right = v
        self._auto_aspect = False
        self._emit_cam({"right": v, "auto_aspect": False})

    @property
    def top(self) -> float:
        return self._top

    @top.setter
    def top(self, val: float) -> None:
        v = _finite(val, "top")
        if v <= self._bottom:
            raise ValueError("top must be > bottom.")
        self._top = v
        self._emit_cam({"top": v})

    @property
    def bottom(self) -> float:
        return self._bottom

    @bottom.setter
    def bottom(self, val: float) -> None:
        v = _finite(val, "bottom")
        if v >= self._top:
            raise ValueError("bottom must be < top.")
        self._bottom = v
        self._emit_cam({"bottom": v})

    def to_spec(self) -> dict[str, Any]:
        spec = super().to_spec()
        spec.update(
            {
                "left": self._left,
                "right": self._right,
                "top": self._top,
                "bottom": self._bottom,
                "frustum_height": self._frustum_height,
                "auto_aspect": self._auto_aspect,
            }
        )
        return spec


Camera3D = _Camera3D
__all__ = ["Camera3D", "OrthographicCamera", "PerspectiveCamera"]
