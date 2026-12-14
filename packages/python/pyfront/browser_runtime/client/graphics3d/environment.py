"""3D Scene Environment, Fog, Tone Mapping, and WebGL Renderer Configuration.

Initialization-only renderer properties (set when `View3D` creates `WebGLRenderer`):
- `antialias`
- `pixel_ratio_max`
- `output_color_space` (`"srgb"` default, or `"linear"`)
- `shadow_type` (`"pcf_soft"` default, `"pcf"`, or `"basic"`)

Dynamically updatable renderer properties (never recreate `WebGLRenderer`):
- `tone_mapping` (`"aces"`, `"neutral"`, `"reinhard"`, `"cineon"`, `"linear"`, `"none"`)
- `tone_mapping_exposure` (`> 0`)
- `shadows_enabled` (`bool`)
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from .core import Scene

OutputColorSpace = Literal["srgb", "linear"]
ToneMappingMode = Literal["none", "linear", "reinhard", "cineon", "aces", "neutral"]
ShadowMapType = Literal["basic", "pcf", "pcf_soft"]

_VALID_TONE_MAPPINGS = ("none", "linear", "reinhard", "cineon", "aces", "neutral")
_VALID_SHADOW_TYPES = ("basic", "pcf", "pcf_soft")


def _finite(v: Any, name: str) -> float:
    f = float(v)
    if not math.isfinite(f):
        raise ValueError(f"{name} must be finite, got {v!r}")
    return f


class Fog:
    """Linear depth fog fading scene objects smoothly into `color` between `near` and `far`."""

    kind: str = "linear"

    def __init__(self, color: str = "#0f172a", near: float = 6.0, far: float = 28.0) -> None:
        self._color = str(color)
        n = _finite(near, "Fog.near")
        f = _finite(far, "Fog.far")
        if n < 0.0 or f <= n:
            raise ValueError("Fog requires 0 <= near < far.")
        self._near = n
        self._far = f
        self._scenes: list[Scene] = []

    def _emit(self) -> None:
        spec = self.to_spec()
        for sc in list(self._scenes):
            sc._emit_op({"op": "update_scene", "fog": spec})

    @property
    def color(self) -> str:
        return self._color

    @color.setter
    def color(self, val: str) -> None:
        s = str(val)
        if s == self._color:
            return
        self._color = s
        self._emit()

    @property
    def near(self) -> float:
        return self._near

    @near.setter
    def near(self, val: float) -> None:
        n = _finite(val, "Fog.near")
        if n < 0.0 or self._far <= n:
            raise ValueError("Fog requires 0 <= near < far.")
        if n == self._near:
            return
        self._near = n
        self._emit()

    @property
    def far(self) -> float:
        return self._far

    @far.setter
    def far(self, val: float) -> None:
        f = _finite(val, "Fog.far")
        if f <= self._near:
            raise ValueError("Fog requires far > near.")
        if f == self._far:
            return
        self._far = f
        self._emit()

    def to_spec(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "color": self._color,
            "near": self._near,
            "far": self._far,
        }


class FogExp2:
    """Exponential-squared fog growing rapidly with `density`."""

    kind: str = "exp2"

    def __init__(self, color: str = "#0f172a", density: float = 0.04) -> None:
        self._color = str(color)
        d = _finite(density, "FogExp2.density")
        if d < 0.0:
            raise ValueError("FogExp2 density must be >= 0.0.")
        self._density = d
        self._scenes: list[Scene] = []

    def _emit(self) -> None:
        spec = self.to_spec()
        for sc in list(self._scenes):
            sc._emit_op({"op": "update_scene", "fog": spec})

    @property
    def color(self) -> str:
        return self._color

    @color.setter
    def color(self, val: str) -> None:
        s = str(val)
        if s == self._color:
            return
        self._color = s
        self._emit()

    @property
    def density(self) -> float:
        return self._density

    @density.setter
    def density(self, val: float) -> None:
        d = _finite(val, "FogExp2.density")
        if d < 0.0:
            raise ValueError("FogExp2 density must be >= 0.0.")
        if d == self._density:
            return
        self._density = d
        self._emit()

    def to_spec(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "color": self._color,
            "density": self._density,
        }


@dataclass(frozen=True, slots=True)
class RendererConfig:
    """Validated WebGL renderer configuration passed to `View3D`."""

    antialias: bool = True
    pixel_ratio_max: float = 2.0
    output_color_space: OutputColorSpace = "srgb"
    tone_mapping: ToneMappingMode = "aces"
    tone_mapping_exposure: float = 1.0
    shadows_enabled: bool = True
    shadow_type: ShadowMapType = "pcf_soft"

    def __post_init__(self) -> None:
        if self.output_color_space not in ("srgb", "linear"):
            raise ValueError(f"Invalid output_color_space {self.output_color_space!r}")
        if self.tone_mapping not in _VALID_TONE_MAPPINGS:
            raise ValueError(
                f"Invalid tone_mapping {self.tone_mapping!r}; "
                f"expected one of {_VALID_TONE_MAPPINGS}"
            )
        if self.shadow_type not in _VALID_SHADOW_TYPES:
            raise ValueError(
                f"Invalid shadow_type {self.shadow_type!r}; expected one of {_VALID_SHADOW_TYPES}"
            )
        exp = _finite(self.tone_mapping_exposure, "tone_mapping_exposure")
        if exp <= 0.0:
            raise ValueError("tone_mapping_exposure must be positive.")
        object.__setattr__(self, "tone_mapping_exposure", exp)
        object.__setattr__(
            self, "pixel_ratio_max", max(1.0, _finite(self.pixel_ratio_max, "pixel_ratio_max"))
        )

    def to_spec(self) -> dict[str, Any]:
        return {
            "antialias": self.antialias,
            "pixel_ratio_max": self.pixel_ratio_max,
            "output_color_space": self.output_color_space,
            "tone_mapping": self.tone_mapping,
            "tone_mapping_exposure": self.tone_mapping_exposure,
            "shadows_enabled": self.shadows_enabled,
            "shadow_type": self.shadow_type,
        }
