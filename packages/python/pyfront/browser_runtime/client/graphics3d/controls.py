"""Python-Owned Interactive 3D Controls (`OrbitControls`, `TransformControls`).

Controls run smoothly at display refresh rate inside browser `requestAnimationFrame`
without per-frame Python Worker round trips. Throttled state snapshots and pointer-end
notifications keep Python-side camera/object state synchronized without fighting input.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any, Literal

from .math3d import Vector3, _finite

if TYPE_CHECKING:
    from .core import Object3D, View3D

TransformMode = Literal["translate", "rotate", "scale"]
TransformSpace = Literal["world", "local"]


def _pos_float(val: Any, name: str) -> float:
    f = _finite(val, name)
    if f <= 0.0:
        raise ValueError(f"{name} must be positive, got {val!r}")
    return f


def _nonneg_float(val: Any, name: str) -> float:
    f = _finite(val, name)
    if f < 0.0:
        raise ValueError(f"{name} must be >= 0.0, got {val!r}")
    return f


class OrbitControls:
    """Browser-driven orbit, zoom, and pan camera controller with zero per-frame IPC."""

    def __init__(
        self,
        *,
        enabled: bool = True,
        target: Vector3 | Sequence[float | int] | None = None,
        enable_rotate: bool = True,
        enable_zoom: bool = True,
        enable_pan: bool = True,
        enable_damping: bool = True,
        damping_factor: float = 0.08,
        auto_rotate: bool = False,
        auto_rotate_speed: float = 2.0,
        min_distance: float = 0.25,
        max_distance: float = 500.0,
        min_polar_angle: float = 0.0,
        max_polar_angle: float = math.pi,
        min_azimuth_angle: float | None = None,
        max_azimuth_angle: float | None = None,
        rotate_speed: float = 1.0,
        zoom_speed: float = 1.0,
        pan_speed: float = 1.0,
        screen_space_panning: bool = True,
        sync_throttle_ms: int = 80,
        on_start: Callable[[dict[str, Any]], Any] | None = None,
        on_change: Callable[[dict[str, Any]], Any] | None = None,
        on_end: Callable[[dict[str, Any]], Any] | None = None,
    ) -> None:
        self._enabled = bool(enabled)
        self._target = Vector3.coerce(target, "target").to_tuple() if target is not None else None
        self._enable_rotate = bool(enable_rotate)
        self._enable_zoom = bool(enable_zoom)
        self._enable_pan = bool(enable_pan)
        self._enable_damping = bool(enable_damping)
        self._damping_factor = max(0.005, min(1.0, _pos_float(damping_factor, "damping_factor")))
        self._auto_rotate = bool(auto_rotate)
        self._auto_rotate_speed = _finite(auto_rotate_speed, "auto_rotate_speed")
        self._min_distance = _nonneg_float(min_distance, "min_distance")
        self._max_distance = _pos_float(max_distance, "max_distance")
        if self._max_distance < self._min_distance:
            raise ValueError("OrbitControls requires max_distance >= min_distance.")
        self._min_polar_angle = max(
            0.0, min(math.pi, _nonneg_float(min_polar_angle, "min_polar_angle"))
        )
        self._max_polar_angle = max(
            0.0, min(math.pi, _nonneg_float(max_polar_angle, "max_polar_angle"))
        )
        if self._max_polar_angle < self._min_polar_angle:
            raise ValueError("OrbitControls requires max_polar_angle >= min_polar_angle.")
        self._min_azimuth_angle = (
            _finite(min_azimuth_angle, "min_azimuth_angle")
            if min_azimuth_angle is not None
            else None
        )
        self._max_azimuth_angle = (
            _finite(max_azimuth_angle, "max_azimuth_angle")
            if max_azimuth_angle is not None
            else None
        )
        self._rotate_speed = _pos_float(rotate_speed, "rotate_speed")
        self._zoom_speed = _pos_float(zoom_speed, "zoom_speed")
        self._pan_speed = _pos_float(pan_speed, "pan_speed")
        self._screen_space_panning = bool(screen_space_panning)
        self._sync_throttle_ms = max(0, int(sync_throttle_ms))
        self.on_start = on_start
        self.on_change = on_change
        self.on_end = on_end
        self._owners: list[View3D] = []

    def _emit_props(self, **props: Any) -> None:
        msg = {"op": "update_orbit_controls", "props": props}
        for v in list(self._owners):
            v._emit_op(msg)

    @property
    def enabled(self) -> bool:
        return self._enabled

    @enabled.setter
    def enabled(self, val: bool) -> None:
        b = bool(val)
        if b != self._enabled:
            self._enabled = b
            self._emit_props(enabled=b)

    @property
    def target(self) -> tuple[float, float, float] | None:
        return self._target

    @target.setter
    def target(self, val: Vector3 | Sequence[float | int]) -> None:
        vec = Vector3.coerce(val, "target").to_tuple()
        self._target = vec
        self._emit_props(target=list(vec))

    @property
    def enable_damping(self) -> bool:
        return self._enable_damping

    @enable_damping.setter
    def enable_damping(self, val: bool) -> None:
        b = bool(val)
        if b != self._enable_damping:
            self._enable_damping = b
            self._emit_props(enable_damping=b)

    @property
    def auto_rotate(self) -> bool:
        return self._auto_rotate

    @auto_rotate.setter
    def auto_rotate(self, val: bool) -> None:
        b = bool(val)
        if b != self._auto_rotate:
            self._auto_rotate = b
            self._emit_props(auto_rotate=b)

    @property
    def auto_rotate_speed(self) -> float:
        return self._auto_rotate_speed

    @auto_rotate_speed.setter
    def auto_rotate_speed(self, val: float) -> None:
        f = _finite(val, "auto_rotate_speed")
        if f != self._auto_rotate_speed:
            self._auto_rotate_speed = f
            self._emit_props(auto_rotate_speed=f)

    @property
    def enable_rotate(self) -> bool:
        return self._enable_rotate

    @enable_rotate.setter
    def enable_rotate(self, val: bool) -> None:
        b = bool(val)
        if b != self._enable_rotate:
            self._enable_rotate = b
            self._emit_props(enable_rotate=b)

    @property
    def enable_zoom(self) -> bool:
        return self._enable_zoom

    @enable_zoom.setter
    def enable_zoom(self, val: bool) -> None:
        b = bool(val)
        if b != self._enable_zoom:
            self._enable_zoom = b
            self._emit_props(enable_zoom=b)

    @property
    def enable_pan(self) -> bool:
        return self._enable_pan

    @enable_pan.setter
    def enable_pan(self, val: bool) -> None:
        b = bool(val)
        if b != self._enable_pan:
            self._enable_pan = b
            self._emit_props(enable_pan=b)

    @property
    def min_distance(self) -> float:
        return self._min_distance

    @min_distance.setter
    def min_distance(self, val: float) -> None:
        f = _nonneg_float(val, "min_distance")
        if f > self._max_distance:
            raise ValueError("min_distance must be <= max_distance.")
        self._min_distance = f
        self._emit_props(min_distance=f)

    @property
    def max_distance(self) -> float:
        return self._max_distance

    @max_distance.setter
    def max_distance(self, val: float) -> None:
        f = _pos_float(val, "max_distance")
        if f < self._min_distance:
            raise ValueError("max_distance must be >= min_distance.")
        self._max_distance = f
        self._emit_props(max_distance=f)

    def reset(self) -> None:
        for v in list(self._owners):
            v._emit_op({"op": "reset_orbit_controls"})

    def _sync_from_browser(self, payload: dict[str, Any]) -> None:
        if isinstance(payload.get("target"), list) and len(payload["target"]) == 3:
            self._target = (
                float(payload["target"][0]),
                float(payload["target"][1]),
                float(payload["target"][2]),
            )

    def to_spec(self) -> dict[str, Any]:
        spec: dict[str, Any] = {
            "enabled": self._enabled,
            "enable_rotate": self._enable_rotate,
            "enable_zoom": self._enable_zoom,
            "enable_pan": self._enable_pan,
            "enable_damping": self._enable_damping,
            "damping_factor": self._damping_factor,
            "auto_rotate": self._auto_rotate,
            "auto_rotate_speed": self._auto_rotate_speed,
            "min_distance": self._min_distance,
            "max_distance": self._max_distance,
            "min_polar_angle": self._min_polar_angle,
            "max_polar_angle": self._max_polar_angle,
            "rotate_speed": self._rotate_speed,
            "zoom_speed": self._zoom_speed,
            "pan_speed": self._pan_speed,
            "screen_space_panning": self._screen_space_panning,
            "sync_throttle_ms": self._sync_throttle_ms,
        }
        if self._target is not None:
            spec["target"] = list(self._target)
        if self._min_azimuth_angle is not None:
            spec["min_azimuth_angle"] = self._min_azimuth_angle
        if self._max_azimuth_angle is not None:
            spec["max_azimuth_angle"] = self._max_azimuth_angle
        return spec


class TransformControls:
    """Interactive 3D translate/rotate/scale gizmo attached to any scene-graph object."""

    def __init__(
        self,
        *,
        object: Object3D | str | None = None,
        mode: TransformMode = "translate",
        space: TransformSpace = "world",
        size: float = 1.0,
        enabled: bool = True,
        translation_snap: float | None = None,
        rotation_snap: float | None = None,
        scale_snap: float | None = None,
        show_x: bool = True,
        show_y: bool = True,
        show_z: bool = True,
        on_change: Callable[[dict[str, Any]], Any] | None = None,
        on_object_change: Callable[[dict[str, Any]], Any] | None = None,
        on_dragging_changed: Callable[[dict[str, Any]], Any] | None = None,
    ) -> None:
        if mode not in ("translate", "rotate", "scale"):
            raise ValueError(f"Invalid TransformControls mode {mode!r}")
        if space not in ("world", "local"):
            raise ValueError(f"Invalid TransformControls space {space!r}")
        self._object_id: str | None = (
            object if isinstance(object, str) else (object.id if object is not None else None)
        )
        self._mode: TransformMode = mode
        self._space: TransformSpace = space
        self._size = _pos_float(size, "TransformControls.size")
        self._enabled = bool(enabled)
        self._translation_snap = (
            _pos_float(translation_snap, "translation_snap")
            if translation_snap is not None
            else None
        )
        self._rotation_snap = (
            _pos_float(rotation_snap, "rotation_snap") if rotation_snap is not None else None
        )
        self._scale_snap = _pos_float(scale_snap, "scale_snap") if scale_snap is not None else None
        self._show_x = bool(show_x)
        self._show_y = bool(show_y)
        self._show_z = bool(show_z)
        self.on_change = on_change
        self.on_object_change = on_object_change
        self.on_dragging_changed = on_dragging_changed
        self._owners: list[View3D] = []

    def _emit_props(self, **props: Any) -> None:
        msg = {"op": "update_transform_controls", "props": props}
        for v in list(self._owners):
            v._emit_op(msg)

    @property
    def object_id(self) -> str | None:
        return self._object_id

    def attach(self, obj: Object3D | str) -> None:
        oid = obj if isinstance(obj, str) else obj.id
        self._object_id = oid
        self._emit_props(object_id=oid)

    def detach(self) -> None:
        self._object_id = None
        self._emit_props(object_id=None)

    @property
    def mode(self) -> TransformMode:
        return self._mode

    @mode.setter
    def mode(self, val: TransformMode) -> None:
        if val not in ("translate", "rotate", "scale"):
            raise ValueError(f"Invalid TransformControls mode {val!r}")
        if val != self._mode:
            self._mode = val
            self._emit_props(mode=val)

    @property
    def space(self) -> TransformSpace:
        return self._space

    @space.setter
    def space(self, val: TransformSpace) -> None:
        if val not in ("world", "local"):
            raise ValueError(f"Invalid TransformControls space {val!r}")
        if val != self._space:
            self._space = val
            self._emit_props(space=val)

    @property
    def enabled(self) -> bool:
        return self._enabled

    @enabled.setter
    def enabled(self, val: bool) -> None:
        b = bool(val)
        if b != self._enabled:
            self._enabled = b
            self._emit_props(enabled=b)

    @property
    def size(self) -> float:
        return self._size

    @size.setter
    def size(self, val: float) -> None:
        s = _pos_float(val, "TransformControls.size")
        if s != self._size:
            self._size = s
            self._emit_props(size=s)

    def to_spec(self) -> dict[str, Any]:
        return {
            "object_id": self._object_id,
            "mode": self._mode,
            "space": self._space,
            "size": self._size,
            "enabled": self._enabled,
            "translation_snap": self._translation_snap,
            "rotation_snap": self._rotation_snap,
            "scale_snap": self._scale_snap,
            "show_x": self._show_x,
            "show_y": self._show_y,
            "show_z": self._show_z,
        }


__all__ = ["OrbitControls", "TransformControls", "TransformMode", "TransformSpace"]
