"""Python-Owned Browser-Driven 3D Keyframe Animation System (Phase H4.6).

PyFront defines tracks, clips, loop modes, speed, and lifecycle callbacks in Python,
while the browser interpolates object and material properties natively at 60fps inside
`requestAnimationFrame` with zero per-frame Worker round trips.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any, Literal

from .math3d import _finite

if TYPE_CHECKING:
    from .core import View3D

TrackTargetProp = Literal[
    "position",
    "rotation",
    "quaternion",
    "scale",
    "color",
    "opacity",
    "emissive_intensity",
    "roughness",
    "metalness",
    "intensity",
]
InterpolationMode = Literal["linear", "step", "ease_in", "ease_out", "ease_in_out"]
LoopMode = Literal["once", "repeat", "pingpong"]

_VALID_PROPS = frozenset(
    {
        "position",
        "rotation",
        "quaternion",
        "scale",
        "color",
        "opacity",
        "emissive_intensity",
        "roughness",
        "metalness",
        "intensity",
    }
)
_VALID_INTERP = frozenset({"linear", "step", "ease_in", "ease_out", "ease_in_out"})
_VALID_LOOPS = frozenset({"once", "repeat", "pingpong"})

_ANIM_SEQ = 0


def _next_anim_id() -> str:
    global _ANIM_SEQ
    _ANIM_SEQ += 1
    return f"anim3d_{_ANIM_SEQ}"


class KeyframeTrack3D:
    """Keyframe timeline mutating one property of an object, light, or material on browser rAF."""

    def __init__(
        self,
        target: Any,
        prop: TrackTargetProp,
        keyframes: Sequence[tuple[float, Any]],
        *,
        interpolation: InterpolationMode = "linear",
    ) -> None:
        if prop not in _VALID_PROPS:
            raise ValueError(f"Unsupported animation track property {prop!r}")
        if interpolation not in _VALID_INTERP:
            raise ValueError(f"Unsupported interpolation mode {interpolation!r}")
        if not keyframes:
            raise ValueError("KeyframeTrack3D requires at least one keyframe.")

        target_id = target if isinstance(target, str) else getattr(target, "id", None)
        if not target_id:
            raise ValueError("KeyframeTrack3D target must have a non-empty .id or string ID.")
        is_mat = prop in ("opacity", "emissive_intensity", "roughness", "metalness") or (
            prop == "color" and hasattr(target, "_textures")
        )
        target_kind = "material" if is_mat else "object"

        parsed: list[tuple[float, Any]] = []
        last_t = -math.inf
        for raw_t, raw_v in keyframes:
            t = _finite(raw_t, "keyframe time")
            if t < 0.0:
                raise ValueError(f"Keyframe time must be >= 0.0, got {t!r}")
            if t < last_t:
                raise ValueError("Keyframe times must be monotonically non-decreasing.")
            last_t = t
            val: Any
            if isinstance(raw_v, (list, tuple)):
                val = [_finite(x, f"{prop} value") for x in raw_v]
            elif hasattr(raw_v, "to_tuple"):
                val = list(raw_v.to_tuple())
            elif isinstance(raw_v, (int, float)) and not isinstance(raw_v, bool):
                val = _finite(raw_v, f"{prop} value")
            else:
                val = str(raw_v)
            parsed.append((t, val))

        self.target_id = str(target_id)
        self.target_kind = target_kind
        self.prop = prop
        self.keyframes = parsed
        self.interpolation = interpolation

    @property
    def duration(self) -> float:
        return self.keyframes[-1][0]

    def to_spec(self) -> dict[str, Any]:
        return {
            "target_id": self.target_id,
            "target_kind": self.target_kind,
            "prop": self.prop,
            "interpolation": self.interpolation,
            "times": [k[0] for k in self.keyframes],
            "values": [k[1] for k in self.keyframes],
        }


class AnimationClip3D:
    """Reusable multi-track 3D keyframe clip."""

    def __init__(
        self,
        name: str,
        tracks: Sequence[KeyframeTrack3D],
        *,
        duration: float | None = None,
    ) -> None:
        if not tracks:
            raise ValueError("AnimationClip3D requires at least one KeyframeTrack3D.")
        self.name = str(name)
        self.tracks = list(tracks)
        natural = max(t.duration for t in self.tracks)
        if duration is not None:
            d = _finite(duration, "duration")
            if d <= 0.0:
                raise ValueError("AnimationClip3D duration must be positive.")
            self.duration = d
        else:
            self.duration = max(1e-3, natural)

    def to_spec(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "duration": self.duration,
            "tracks": [t.to_spec() for t in self.tracks],
        }


class Animation3D:
    """Playback controller for an `AnimationClip3D` attached to a `View3D`."""

    def __init__(
        self,
        clip: AnimationClip3D,
        *,
        loop: LoopMode = "once",
        repetitions: int | None = None,
        speed: float = 1.0,
        auto_play: bool = True,
        on_finished: Callable[[dict[str, Any]], Any] | None = None,
        on_loop: Callable[[dict[str, Any]], Any] | None = None,
        id: str | None = None,
    ) -> None:
        if loop not in _VALID_LOOPS:
            raise ValueError(f"Unsupported loop mode {loop!r}")
        sp = _finite(speed, "Animation3D.speed")
        if sp < 0.0:
            raise ValueError("Animation3D speed must be >= 0.0.")
        self.id = id or _next_anim_id()
        self.clip = clip
        self._loop: LoopMode = loop
        self._repetitions = int(repetitions) if repetitions is not None else None
        self._speed = sp
        self._playing = bool(auto_play)
        self._time = 0.0
        self.on_finished = on_finished
        self.on_loop = on_loop
        self._owners: list[View3D] = []

    @property
    def playing(self) -> bool:
        return self._playing

    def play(self) -> None:
        self._playing = True
        for v in list(self._owners):
            v._emit_op({"op": "anim_control", "anim_id": self.id, "action": "play"})

    def pause(self) -> None:
        self._playing = False
        for v in list(self._owners):
            v._emit_op({"op": "anim_control", "anim_id": self.id, "action": "pause"})

    def stop(self) -> None:
        self._playing = False
        self._time = 0.0
        for v in list(self._owners):
            v._emit_op({"op": "anim_control", "anim_id": self.id, "action": "stop"})

    def seek(self, time_sec: float) -> None:
        t = max(0.0, min(self.clip.duration, _finite(time_sec, "seek time")))
        self._time = t
        for v in list(self._owners):
            v._emit_op({"op": "anim_control", "anim_id": self.id, "action": "seek", "time": t})

    def _emit_ctrl(self, **props: Any) -> None:
        for v in list(self._owners):
            v._emit_op({"op": "anim_control", "anim_id": self.id, **props})

    @property
    def speed(self) -> float:
        return self._speed

    @speed.setter
    def speed(self, val: float) -> None:
        sp = _finite(val, "Animation3D.speed")
        if sp < 0.0:
            raise ValueError("Animation3D speed must be >= 0.0.")
        self._speed = sp
        self._emit_ctrl(action="config", speed=sp)

    def _handle_event(self, payload: dict[str, Any]) -> None:
        name = str(payload.get("name", ""))
        if name == "animation_finished":
            self._playing = False
            if self.on_finished is not None:
                self.on_finished(payload)
        elif name == "animation_loop" and self.on_loop is not None:
            self.on_loop(payload)

    def to_spec(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "clip": self.clip.to_spec(),
            "loop": self._loop,
            "repetitions": self._repetitions,
            "speed": self._speed,
            "playing": self._playing,
            "time": self._time,
        }


__all__ = [
    "Animation3D",
    "AnimationClip3D",
    "InterpolationMode",
    "KeyframeTrack3D",
    "LoopMode",
    "TrackTargetProp",
]
