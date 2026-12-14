"""H3.4 Reusable 2D Graphics Animation Primitives (`pf.animate` / `Animation`).

Python configures animations and reacts to completion/cancellation events while the
browser executes 60 FPS requestAnimationFrame interpolation in `bridge/anim.js` with
zero per-frame Worker round trips and automatic `prefers-reduced-motion` support.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

from . import graphics as gfx
from . import svg as svg_mod
from .browser import _TRANSPORT
from .gfx_interaction import _parse_svg_trs_parts
from .reactive import State

_ANIM_SEQ = 0


def _next_anim_id() -> str:
    global _ANIM_SEQ
    _ANIM_SEQ += 1
    return f"anim_{_ANIM_SEQ}"


def _resolve(v: Any) -> Any:
    if hasattr(v, "value"):
        return v.value
    return v() if callable(v) else v


def _parse_hex(raw: str) -> tuple[int, int, int, float] | None:
    s = raw.strip()
    if not s.startswith("#"):
        return None
    h = s[1:]
    if len(h) in (3, 4):
        h = "".join(c * 2 for c in h)
    if len(h) == 6:
        h += "ff"
    if len(h) != 8:
        return None
    try:
        n = int(h, 16)
    except ValueError:
        return None
    return ((n >> 24) & 255, (n >> 16) & 255, (n >> 8) & 255, (n & 255) / 255.0)


def _eval_easing(name: str, t: float) -> float:
    u = max(0.0, min(1.0, t))
    if name == "ease_in":
        return u * u * u
    if name == "ease_out":
        inv = 1.0 - u
        return 1.0 - inv * inv * inv
    if name == "ease_in_out":
        return 4.0 * u * u * u if u < 0.5 else 1.0 - ((-2.0 * u + 2.0) ** 3) / 2.0
    if name == "ease_out_back":
        c1 = 1.70158
        c3 = c1 + 1.0
        return 1.0 + c3 * ((u - 1.0) ** 3) + c1 * ((u - 1.0) ** 2)
    return u


def _interp_value(a: Any, b: Any, factor: float) -> Any:
    if isinstance(a, str) and isinstance(b, str):
        ca, cb = _parse_hex(a), _parse_hex(b)
        if ca is not None and cb is not None:
            r = round(ca[0] + (cb[0] - ca[0]) * factor)
            g = round(ca[1] + (cb[1] - ca[1]) * factor)
            bl = round(ca[2] + (cb[2] - ca[2]) * factor)
            al = ca[3] + (cb[3] - ca[3]) * factor
            if al >= 0.999:
                return f"#{r:02x}{g:02x}{bl:02x}"
            return f"rgba({r}, {g}, {bl}, {al:.3f})"
        return b if factor >= 0.5 else a
    fa, fb = float(a), float(b)
    return fa + (fb - fa) * factor


class Animation:
    """Browser-executed keyframe tween controller over a Canvas or SVG node."""

    def __init__(
        self,
        target: gfx.GraphicsNode | svg_mod.SVGNode,
        *,
        duration: float = 0.35,
        delay: float = 0.0,
        easing: str = "ease_out",
        repeat: int | float = 1,
        alternate: bool = False,
        respect_reduced_motion: bool = True,
        on_complete: Callable[[Animation], Any] | None = None,
        x: float | None = None,
        y: float | None = None,
        tx: float | None = None,
        ty: float | None = None,
        rotation: float | None = None,
        scale: float | None = None,
        scale_x: float | None = None,
        scale_y: float | None = None,
        opacity: float | None = None,
        fill: str | None = None,
        stroke: str | None = None,
    ) -> None:
        self.id = _next_anim_id()
        self.target = target
        self.duration = max(0.001, float(duration))
        self.delay = max(0.0, float(delay))
        self.easing = easing
        self.repeat = -1 if (repeat == -1 or math.isinf(float(repeat))) else max(1, int(repeat))
        self.alternate = bool(alternate)
        self.respect_reduced_motion = bool(respect_reduced_motion)
        self.on_complete = on_complete
        self.status: State[str] = State("idle", name=f"anim_status_{self.id}")

        self._end_targets: dict[str, Any] = {}
        raw_map: dict[str, Any] = {
            "x": x,
            "y": y,
            "tx": tx,
            "ty": ty,
            "rotation": rotation,
            "scale_x": scale if scale is not None else scale_x,
            "scale_y": scale if scale is not None else scale_y,
            "opacity": opacity,
            "fill": fill,
            "stroke": stroke,
        }
        for k, v in raw_map.items():
            if v is not None:
                self._end_targets[k] = v

        self._props_spec: dict[str, list[Any]] = {}
        self._subscribed: bool = False

    def _capture_from_values(self) -> dict[str, list[Any]]:
        pairs: dict[str, list[Any]] = {}
        if isinstance(self.target, svg_mod.SVGNode):
            tx0, ty0, rot0, sx0, sy0 = _parse_svg_trs_parts(self.target.raw_attrs.get("transform"))
            svg_starts: dict[str, Any] = {
                "tx": tx0,
                "ty": ty0,
                "rotation": rot0,
                "scale_x": sx0,
                "scale_y": sy0,
                "opacity": float(_resolve(self.target.raw_attrs.get("opacity", 1.0))),
                "fill": str(_resolve(self.target.raw_attrs.get("fill", "#000000"))),
                "stroke": str(_resolve(self.target.raw_attrs.get("stroke", "#000000"))),
            }
            if self.target.tag in ("circle", "ellipse"):
                svg_starts["x"] = float(_resolve(self.target.raw_attrs.get("cx", 0.0)))
                svg_starts["y"] = float(_resolve(self.target.raw_attrs.get("cy", 0.0)))
            else:
                svg_starts["x"] = float(_resolve(self.target.raw_attrs.get("x", 0.0)))
                svg_starts["y"] = float(_resolve(self.target.raw_attrs.get("y", 0.0)))
            for k, end_val in self._end_targets.items():
                pairs[k] = [svg_starts.get(k, end_val), end_val]
        else:
            node = self.target
            for k, end_val in self._end_targets.items():
                cur = _resolve(getattr(node, k, end_val))
                if cur is None:
                    cur = end_val
                pairs[k] = [float(cur) if not isinstance(end_val, str) else str(cur), end_val]
        self._props_spec = pairs
        return pairs

    def _backend_and_root_id(self) -> tuple[str | None, str | None]:
        if isinstance(self.target, svg_mod.SVGNode):
            owner = self.target._svg_owner
            if owner is not None and owner._mounted_root_id:
                return "svg", owner._mounted_root_id
            return None, None
        ly = self.target._layer
        canvas = ly._canvas if ly is not None else None
        if canvas is not None and canvas._mounted_node_id:
            return "canvas", canvas._mounted_node_id
        return None, None

    def _apply_python_values(self, values: dict[str, Any]) -> None:
        if isinstance(self.target, svg_mod.SVGNode):
            tx, ty, rot, sx, sy = _parse_svg_trs_parts(self.target.raw_attrs.get("transform"))
            has_trs = False
            for k, val in values.items():
                if k == "tx":
                    tx, has_trs = float(val), True
                elif k == "ty":
                    ty, has_trs = float(val), True
                elif k == "rotation":
                    rot, has_trs = float(val), True
                elif k == "scale_x":
                    sx, has_trs = float(val), True
                elif k == "scale_y":
                    sy, has_trs = float(val), True
                elif k == "x" and self.target.tag in ("circle", "ellipse"):
                    self.target.set_attr("cx", val)
                elif k == "y" and self.target.tag in ("circle", "ellipse"):
                    self.target.set_attr("cy", val)
                else:
                    self.target.set_attr(k, val)
            if has_trs:
                parts: list[str] = []
                if abs(tx) > 1e-6 or abs(ty) > 1e-6:
                    parts.append(f"translate({tx:g}, {ty:g})")
                if abs(rot) > 1e-6:
                    parts.append(f"rotate({rot:g})")
                if abs(sx - 1.0) > 1e-6 or abs(sy - 1.0) > 1e-6:
                    parts.append(f"scale({sx:g}, {sy:g})")
                self.target.set_attr("transform", " ".join(parts) if parts else None)
            return

        for k, val in values.items():
            if hasattr(self.target, k):
                setattr(self.target, k, val)
        self.target.mark_dirty()

    def interpolate_at(self, elapsed_seconds: float) -> dict[str, Any]:
        """Compute interpolated property dictionary at `elapsed_seconds`."""
        if not self._props_spec:
            self._capture_from_values()
        if elapsed_seconds < self.delay:
            return {k: pair[0] for k, pair in self._props_spec.items()}
        active_t = elapsed_seconds - self.delay
        cycle = int(active_t // self.duration)
        max_rep = float("inf") if self.repeat < 0 else self.repeat
        if cycle >= max_rep:
            raw_prog = 0.0 if (self.alternate and self.repeat > 0 and self.repeat % 2 == 0) else 1.0
        else:
            raw_prog = (active_t % self.duration) / self.duration
            if self.alternate and cycle % 2 == 1:
                raw_prog = 1.0 - raw_prog
        eased = _eval_easing(self.easing, raw_prog)
        return {k: _interp_value(pair[0], pair[1], eased) for k, pair in self._props_spec.items()}

    def play(self) -> Animation:
        pairs = self._capture_from_values()
        self.status.set("running")
        backend, root_id = self._backend_and_root_id()
        if backend is None or root_id is None:
            return self

        def _on_status(payload: Any) -> None:
            if not isinstance(payload, dict):
                return
            st = str(payload.get("state", "finished"))
            if st == "finished":
                end_vals = payload.get("values") or {k: p[1] for k, p in pairs.items()}
                self._apply_python_values(end_vals)
                self.status.set("finished")
                if self.on_complete is not None:
                    self.on_complete(self)
            elif st == "cancelled":
                self.status.set("cancelled")
            if self._subscribed:
                _TRANSPORT.unsubscribe(self.id)
                self._subscribed = False

        if self._subscribed:
            _TRANSPORT.unsubscribe(self.id)
        _TRANSPORT.subscribe(self.id, _on_status)
        self._subscribed = True
        _TRANSPORT.notify(
            "gfx_anim",
            "play",
            [
                backend,
                root_id,
                {
                    "anim_id": self.id,
                    "target_id": self.target.id,
                    "duration_ms": self.duration * 1000.0,
                    "delay_ms": self.delay * 1000.0,
                    "easing": self.easing,
                    "repeat": self.repeat,
                    "alternate": self.alternate,
                    "respect_reduced_motion": self.respect_reduced_motion,
                    "props": pairs,
                },
            ],
        )
        return self

    def pause(self) -> None:
        if self.status.peek() != "running":
            return
        self.status.set("paused")
        backend, root_id = self._backend_and_root_id()
        if backend and root_id:
            _TRANSPORT.notify("gfx_anim", "control", [backend, root_id, self.id, "pause"])

    def resume(self) -> None:
        if self.status.peek() != "paused":
            return
        self.status.set("running")
        backend, root_id = self._backend_and_root_id()
        if backend and root_id:
            _TRANSPORT.notify("gfx_anim", "control", [backend, root_id, self.id, "resume"])

    def cancel(self) -> None:
        self.status.set("cancelled")
        backend, root_id = self._backend_and_root_id()
        if backend and root_id:
            _TRANSPORT.notify("gfx_anim", "control", [backend, root_id, self.id, "cancel"])
        if self._subscribed:
            _TRANSPORT.unsubscribe(self.id)
            self._subscribed = False


def animate(
    target: gfx.GraphicsNode | svg_mod.SVGNode,
    *,
    duration: float = 0.35,
    delay: float = 0.0,
    easing: str = "ease_out",
    repeat: int | float = 1,
    alternate: bool = False,
    respect_reduced_motion: bool = True,
    on_complete: Callable[[Animation], Any] | None = None,
    x: float | None = None,
    y: float | None = None,
    tx: float | None = None,
    ty: float | None = None,
    rotation: float | None = None,
    scale: float | None = None,
    scale_x: float | None = None,
    scale_y: float | None = None,
    opacity: float | None = None,
    fill: str | None = None,
    stroke: str | None = None,
) -> Animation:
    """Create a browser-scheduled keyframe `Animation` on a Canvas or SVG node."""
    return Animation(
        target,
        duration=duration,
        delay=delay,
        easing=easing,
        repeat=repeat,
        alternate=alternate,
        respect_reduced_motion=respect_reduced_motion,
        on_complete=on_complete,
        x=x,
        y=y,
        tx=tx,
        ty=ty,
        rotation=rotation,
        scale=scale,
        scale_x=scale_x,
        scale_y=scale_y,
        opacity=opacity,
        fill=fill,
        stroke=stroke,
    )


__all__ = ["Animation", "animate"]
