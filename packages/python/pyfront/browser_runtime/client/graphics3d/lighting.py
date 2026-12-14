"""Python-Owned 3D Lighting & Shadow Configuration System.

Supports:
- `AmbientLight`, `HemisphereLight`, `DirectionalLight`, `PointLight`, `SpotLight`
- Opt-in `ShadowConfig` with quality presets (`"low"`, `"medium"`, `"high"`), custom
  `map_size`, `bias`, `normal_bias`, `radius`, and directional `camera_bounds`.
- Incremental light & target updates preserving live browser Three.js object identity.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any, Literal

from ..reactive import Computed, Effect, State, use_scope
from .core import Object3D
from .math3d import Vector3

if TYPE_CHECKING:
    from .core import View3D

ShadowQuality = Literal["low", "medium", "high"]
_QUALITY_MAP_SIZES: dict[ShadowQuality, tuple[int, int]] = {
    "low": (512, 512),
    "medium": (1024, 1024),
    "high": (2048, 2048),
}


def _is_reactive(val: Any) -> bool:
    return isinstance(val, (State, Computed)) or callable(val)


def _resolve(val: Any) -> Any:
    if hasattr(val, "value"):
        return val.value
    return val() if callable(val) else val


def _finite(v: Any, name: str) -> float:
    f = float(v)
    if not math.isfinite(f):
        raise ValueError(f"{name} must be finite, got {v!r}")
    return f


def _nonneg(v: Any, name: str) -> float:
    f = _finite(v, name)
    if f < 0.0:
        raise ValueError(f"{name} must be >= 0.0, got {v!r}")
    return f


class ShadowConfig:
    """Opt-in per-light shadow configuration (disabled by default to avoid hidden GPU cost)."""

    def __init__(
        self,
        *,
        enabled: bool = False,
        quality: ShadowQuality | None = None,
        map_size: tuple[int, int] = (1024, 1024),
        bias: float = -0.0005,
        normal_bias: float = 0.02,
        radius: float = 1.0,
        camera_bounds: tuple[float, float, float, float, float, float] = (
            -6.0, 6.0, 6.0, -6.0, 0.5, 40.0
        ),
    ) -> None:
        self._enabled = bool(enabled)
        if quality is not None:
            if quality not in _QUALITY_MAP_SIZES:
                raise ValueError(f"Unknown shadow quality {quality!r}")
            map_size = _QUALITY_MAP_SIZES[quality]
        self._map_size = self._validate_map_size(map_size)
        self._bias = _finite(bias, "shadow.bias")
        self._normal_bias = _finite(normal_bias, "shadow.normal_bias")
        self._radius = _nonneg(radius, "shadow.radius")
        self._camera_bounds = self._validate_bounds(camera_bounds)
        self._light: Light | None = None

    @staticmethod
    def _validate_map_size(sz: Sequence[int]) -> tuple[int, int]:
        items = tuple(sz)
        if len(items) != 2:
            raise ValueError("shadow.map_size must be a 2-tuple (width, height)")
        w, h = int(items[0]), int(items[1])
        if w < 64 or h < 64 or w > 8192 or h > 8192:
            raise ValueError(f"shadow.map_size dimensions must be within [64, 8192], got {(w, h)}")
        return (w, h)

    @staticmethod
    def _validate_bounds(
        b: Sequence[float | int],
    ) -> tuple[float, float, float, float, float, float]:
        items = tuple(_finite(v, "camera_bounds") for v in b)
        if len(items) != 6:
            raise ValueError("camera_bounds expects 6 values (left, right, top, bottom, near, far)")
        left, right, top, bottom, near, far = items
        if right <= left or top <= bottom or near <= 0.0 or far <= near:
            raise ValueError("camera_bounds requires right > left, top > bottom, 0 < near < far.")
        return (left, right, top, bottom, near, far)

    def _emit_shadow(self) -> None:
        if self._light is not None:
            self._light._emit_to_views(
                {
                    "op": "update_light",
                    "object_id": self._light.id,
                    "shadow": self.to_spec(),
                }
            )

    @property
    def enabled(self) -> bool:
        return self._enabled

    @enabled.setter
    def enabled(self, val: bool) -> None:
        b = bool(val)
        if b == self._enabled:
            return
        self._enabled = b
        self._emit_shadow()

    @property
    def quality(self) -> ShadowQuality | None:
        for name, dims in _QUALITY_MAP_SIZES.items():
            if dims == self._map_size:
                return name
        return None

    @quality.setter
    def quality(self, preset: ShadowQuality) -> None:
        if preset not in _QUALITY_MAP_SIZES:
            raise ValueError(f"Unknown shadow quality preset {preset!r}")
        self.map_size = _QUALITY_MAP_SIZES[preset]

    @property
    def map_size(self) -> tuple[int, int]:
        return self._map_size

    @map_size.setter
    def map_size(self, val: tuple[int, int]) -> None:
        dims = self._validate_map_size(val)
        if dims == self._map_size:
            return
        self._map_size = dims
        self._emit_shadow()

    @property
    def bias(self) -> float:
        return self._bias

    @bias.setter
    def bias(self, val: float) -> None:
        f = _finite(val, "shadow.bias")
        if f == self._bias:
            return
        self._bias = f
        self._emit_shadow()

    @property
    def normal_bias(self) -> float:
        return self._normal_bias

    @normal_bias.setter
    def normal_bias(self, val: float) -> None:
        f = _finite(val, "shadow.normal_bias")
        if f == self._normal_bias:
            return
        self._normal_bias = f
        self._emit_shadow()

    @property
    def radius(self) -> float:
        return self._radius

    @radius.setter
    def radius(self, val: float) -> None:
        f = _nonneg(val, "shadow.radius")
        if f == self._radius:
            return
        self._radius = f
        self._emit_shadow()

    @property
    def camera_bounds(self) -> tuple[float, float, float, float, float, float]:
        return self._camera_bounds

    @camera_bounds.setter
    def camera_bounds(self, val: tuple[float, float, float, float, float, float]) -> None:
        b = self._validate_bounds(val)
        if b == self._camera_bounds:
            return
        self._camera_bounds = b
        self._emit_shadow()

    def to_spec(self) -> dict[str, Any]:
        return {
            "enabled": self._enabled,
            "map_size": list(self._map_size),
            "bias": self._bias,
            "normal_bias": self._normal_bias,
            "radius": self._radius,
            "camera_bounds": list(self._camera_bounds),
        }


class Light(Object3D):
    """Base Python-owned 3D light node participating cleanly in scene hierarchy & transforms."""

    kind: str = "light"
    supports_shadow: bool = False

    def __init__(
        self,
        *,
        color: Any = "#ffffff",
        intensity: Any = 1.0,
        position: Any = (0.0, 0.0, 0.0),
        visible: Any = True,
        cast_shadow: bool = False,
        shadow: ShadowConfig | None = None,
        name: str = "",
        metadata: dict[str, Any] | None = None,
        id: str | None = None,
    ) -> None:
        super().__init__(
            position=position,
            visible=visible,
            name=name,
            metadata=metadata,
            id=id,
        )
        self._color = color if _is_reactive(color) else str(color)
        self._intensity = (
            intensity if _is_reactive(intensity) else _nonneg(intensity, "Light.intensity")
        )
        self.shadow = shadow or ShadowConfig(enabled=bool(cast_shadow))
        if cast_shadow:
            self.shadow._enabled = True
        self.shadow._light = self

    @property
    def color(self) -> str:
        return str(_resolve(self._color))

    @color.setter
    def color(self, val: Any) -> None:
        s = str(_resolve(val))
        if not _is_reactive(self._color) and s == self._color:
            return
        self._color = val if _is_reactive(val) else s
        self._emit_to_views({"op": "update_light", "object_id": self.id, "color": s})

    @property
    def intensity(self) -> float:
        return _nonneg(_resolve(self._intensity), "Light.intensity")

    @intensity.setter
    def intensity(self, val: float) -> None:
        f = _nonneg(val, "Light.intensity")
        if not _is_reactive(self._intensity) and f == self._intensity:
            return
        self._intensity = f
        self._emit_to_views({"op": "update_light", "object_id": self.id, "intensity": f})

    @property
    def cast_shadow(self) -> bool:
        return self.supports_shadow and self.shadow.enabled

    @cast_shadow.setter
    def cast_shadow(self, val: bool) -> None:
        if not self.supports_shadow and val:
            raise ValueError(f"{type(self).__name__} does not support shadow casting.")
        self.shadow.enabled = bool(val)

    def _light_reactive_fields(self) -> dict[str, Any]:
        return {"color": self._color, "intensity": self._intensity}

    def _bind_extra_reactive(self, view: View3D, scope: Any) -> None:
        with use_scope(scope):
            for fname, fval in self._light_reactive_fields().items():
                if _is_reactive(fval):
                    first = True

                    def _watch_l(k: str = fname, src: Any = fval) -> None:
                        nonlocal first
                        raw = _resolve(src)
                        val: Any = (
                            Vector3.coerce(raw, k).to_tuple()
                            if k == "target"
                            else (_nonneg(raw, k) if isinstance(raw, (int, float)) else str(raw))
                        )
                        if isinstance(val, tuple):
                            val = list(val)
                        if first:
                            first = False
                            return
                        view._emit_op({"op": "update_light", "object_id": self.id, k: val})

                    Effect(_watch_l)

    def to_spec(self) -> dict[str, Any]:
        spec = super().to_spec()
        spec["color"] = self.color
        spec["intensity"] = self.intensity
        if self.supports_shadow:
            spec["shadow"] = self.shadow.to_spec()
        return spec


class AmbientLight(Light):
    """Uniform global ambient illumination (does not cast shadows)."""

    kind = "ambient_light"
    supports_shadow = False

    def __init__(
        self,
        color: Any = "#ffffff",
        intensity: Any = 0.6,
        *,
        visible: Any = True,
        name: str = "",
        metadata: dict[str, Any] | None = None,
        id: str | None = None,
    ) -> None:
        super().__init__(
            color=color,
            intensity=intensity,
            visible=visible,
            name=name,
            metadata=metadata,
            id=id,
        )


class HemisphereLight(Light):
    """Two-pole sky-to-ground gradient illumination."""

    kind = "hemisphere_light"
    supports_shadow = False

    def __init__(
        self,
        sky_color: Any = "#93c5fd",
        ground_color: Any = "#1e293b",
        intensity: Any = 0.7,
        *,
        position: Any = (0.0, 10.0, 0.0),
        visible: Any = True,
        name: str = "",
        metadata: dict[str, Any] | None = None,
        id: str | None = None,
    ) -> None:
        super().__init__(
            color=sky_color,
            intensity=intensity,
            position=position,
            visible=visible,
            name=name,
            metadata=metadata,
            id=id,
        )
        self._ground_color = ground_color if _is_reactive(ground_color) else str(ground_color)

    @property
    def sky_color(self) -> str:
        return self.color

    @sky_color.setter
    def sky_color(self, val: str) -> None:
        self.color = val

    @property
    def ground_color(self) -> str:
        return str(_resolve(self._ground_color))

    @ground_color.setter
    def ground_color(self, val: str) -> None:
        s = str(val)
        if not _is_reactive(self._ground_color) and s == self._ground_color:
            return
        self._ground_color = s
        self._emit_to_views({"op": "update_light", "object_id": self.id, "ground_color": s})

    def _light_reactive_fields(self) -> dict[str, Any]:
        fields = super()._light_reactive_fields()
        fields["ground_color"] = self._ground_color
        return fields

    def to_spec(self) -> dict[str, Any]:
        spec = super().to_spec()
        spec["ground_color"] = self.ground_color
        return spec


class DirectionalLight(Light):
    """Parallel sun-like directional light source with optional orthographic shadow map."""

    kind = "directional_light"
    supports_shadow = True

    def __init__(
        self,
        color: Any = "#ffffff",
        intensity: Any = 1.2,
        *,
        position: Any = (5.0, 8.0, 6.0),
        target: Any = (0.0, 0.0, 0.0),
        visible: Any = True,
        cast_shadow: bool = False,
        shadow: ShadowConfig | None = None,
        name: str = "",
        metadata: dict[str, Any] | None = None,
        id: str | None = None,
    ) -> None:
        super().__init__(
            color=color,
            intensity=intensity,
            position=position,
            visible=visible,
            cast_shadow=cast_shadow,
            shadow=shadow,
            name=name,
            metadata=metadata,
            id=id,
        )
        self._target = (
            target if _is_reactive(target) else Vector3.coerce(target, "target").to_tuple()
        )

    @property
    def target(self) -> tuple[float, float, float]:
        return Vector3.coerce(_resolve(self._target), "target").to_tuple()

    @target.setter
    def target(self, val: Vector3 | Sequence[float | int]) -> None:
        vec = Vector3.coerce(val, "target").to_tuple()
        if not _is_reactive(self._target) and vec == self._target:
            return
        self._target = vec
        self._emit_to_views({"op": "update_light", "object_id": self.id, "target": list(vec)})

    def _light_reactive_fields(self) -> dict[str, Any]:
        fields = super()._light_reactive_fields()
        fields["target"] = self._target
        return fields

    def to_spec(self) -> dict[str, Any]:
        spec = super().to_spec()
        spec["target"] = list(self.target)
        return spec


class PointLight(Light):
    """Omnidirectional point light with inverse-distance attenuation."""

    kind = "point_light"
    supports_shadow = True

    def __init__(
        self,
        color: Any = "#ffffff",
        intensity: Any = 20.0,
        *,
        position: Any = (0.0, 3.0, 0.0),
        distance: Any = 0.0,
        decay: Any = 2.0,
        visible: Any = True,
        cast_shadow: bool = False,
        shadow: ShadowConfig | None = None,
        name: str = "",
        metadata: dict[str, Any] | None = None,
        id: str | None = None,
    ) -> None:
        super().__init__(
            color=color,
            intensity=intensity,
            position=position,
            visible=visible,
            cast_shadow=cast_shadow,
            shadow=shadow,
            name=name,
            metadata=metadata,
            id=id,
        )
        self._distance = (
            distance if _is_reactive(distance) else _nonneg(distance, "PointLight.distance")
        )
        self._decay = decay if _is_reactive(decay) else _nonneg(decay, "PointLight.decay")

    @property
    def distance(self) -> float:
        return _nonneg(_resolve(self._distance), "PointLight.distance")

    @distance.setter
    def distance(self, val: float) -> None:
        f = _nonneg(val, "PointLight.distance")
        if not _is_reactive(self._distance) and f == self._distance:
            return
        self._distance = f
        self._emit_to_views({"op": "update_light", "object_id": self.id, "distance": f})

    @property
    def decay(self) -> float:
        return _nonneg(_resolve(self._decay), "PointLight.decay")

    @decay.setter
    def decay(self, val: float) -> None:
        f = _nonneg(val, "PointLight.decay")
        if not _is_reactive(self._decay) and f == self._decay:
            return
        self._decay = f
        self._emit_to_views({"op": "update_light", "object_id": self.id, "decay": f})

    def _light_reactive_fields(self) -> dict[str, Any]:
        fields = super()._light_reactive_fields()
        fields["distance"] = self._distance
        fields["decay"] = self._decay
        return fields

    def to_spec(self) -> dict[str, Any]:
        spec = super().to_spec()
        spec["distance"] = self.distance
        spec["decay"] = self.decay
        return spec


class SpotLight(Light):
    """Cone-shaped spotlight aiming at `target` with soft `penumbra` falloff."""

    kind = "spot_light"
    supports_shadow = True

    def __init__(
        self,
        color: Any = "#ffffff",
        intensity: Any = 35.0,
        *,
        position: Any = (3.0, 5.0, 3.0),
        target: Any = (0.0, 0.0, 0.0),
        angle: Any = math.pi / 4.0,
        penumbra: Any = 0.25,
        distance: Any = 0.0,
        decay: Any = 2.0,
        visible: Any = True,
        cast_shadow: bool = False,
        shadow: ShadowConfig | None = None,
        name: str = "",
        metadata: dict[str, Any] | None = None,
        id: str | None = None,
    ) -> None:
        super().__init__(
            color=color,
            intensity=intensity,
            position=position,
            visible=visible,
            cast_shadow=cast_shadow,
            shadow=shadow,
            name=name,
            metadata=metadata,
            id=id,
        )
        self._target = (
            target if _is_reactive(target) else Vector3.coerce(target, "target").to_tuple()
        )
        self._angle = angle if _is_reactive(angle) else self._val_angle(angle)
        self._penumbra = penumbra if _is_reactive(penumbra) else self._val_penumbra(penumbra)
        self._distance = (
            distance if _is_reactive(distance) else _nonneg(distance, "SpotLight.distance")
        )
        self._decay = decay if _is_reactive(decay) else _nonneg(decay, "SpotLight.decay")

    @staticmethod
    def _val_angle(v: Any) -> float:
        a = _finite(v, "SpotLight.angle")
        if a <= 0.0 or a > math.pi / 2.0:
            raise ValueError(f"SpotLight.angle must be in (0, pi/2], got {v!r}")
        return a

    @staticmethod
    def _val_penumbra(v: Any) -> float:
        p = _finite(v, "SpotLight.penumbra")
        if p < 0.0 or p > 1.0:
            raise ValueError(f"SpotLight.penumbra must be in [0.0, 1.0], got {v!r}")
        return p

    @property
    def target(self) -> tuple[float, float, float]:
        return Vector3.coerce(_resolve(self._target), "target").to_tuple()

    @target.setter
    def target(self, val: Vector3 | Sequence[float | int]) -> None:
        vec = Vector3.coerce(val, "target").to_tuple()
        if not _is_reactive(self._target) and vec == self._target:
            return
        self._target = vec
        self._emit_to_views({"op": "update_light", "object_id": self.id, "target": list(vec)})

    @property
    def angle(self) -> float:
        return self._val_angle(_resolve(self._angle))

    @angle.setter
    def angle(self, val: float) -> None:
        a = self._val_angle(val)
        if not _is_reactive(self._angle) and a == self._angle:
            return
        self._angle = a
        self._emit_to_views({"op": "update_light", "object_id": self.id, "angle": a})

    @property
    def penumbra(self) -> float:
        return self._val_penumbra(_resolve(self._penumbra))

    @penumbra.setter
    def penumbra(self, val: float) -> None:
        p = self._val_penumbra(val)
        if not _is_reactive(self._penumbra) and p == self._penumbra:
            return
        self._penumbra = p
        self._emit_to_views({"op": "update_light", "object_id": self.id, "penumbra": p})

    @property
    def distance(self) -> float:
        return _nonneg(_resolve(self._distance), "SpotLight.distance")

    @distance.setter
    def distance(self, val: float) -> None:
        f = _nonneg(val, "SpotLight.distance")
        if not _is_reactive(self._distance) and f == self._distance:
            return
        self._distance = f
        self._emit_to_views({"op": "update_light", "object_id": self.id, "distance": f})

    @property
    def decay(self) -> float:
        return _nonneg(_resolve(self._decay), "SpotLight.decay")

    @decay.setter
    def decay(self, val: float) -> None:
        f = _nonneg(val, "SpotLight.decay")
        if not _is_reactive(self._decay) and f == self._decay:
            return
        self._decay = f
        self._emit_to_views({"op": "update_light", "object_id": self.id, "decay": f})

    def _light_reactive_fields(self) -> dict[str, Any]:
        fields = super()._light_reactive_fields()
        fields.update(
            {
                "target": self._target,
                "angle": self._angle,
                "penumbra": self._penumbra,
                "distance": self._distance,
                "decay": self._decay,
            }
        )
        return fields

    def to_spec(self) -> dict[str, Any]:
        spec = super().to_spec()
        spec.update(
            {
                "target": list(self.target),
                "angle": self.angle,
                "penumbra": self.penumbra,
                "distance": self.distance,
                "decay": self.decay,
            }
        )
        return spec
