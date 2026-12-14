"""PyFront-owned Python SVG object model, Path builder, reactivity, and events."""

from __future__ import annotations

import inspect
import math
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from .browser import _TRANSPORT
from .components import VNode, validate_style
from .gfx_core import BBox, Matrix2D
from .reactive import Computed, Effect, Scope, State, use_scope
from .svg_io import import_svg, svg_to_string

_SVG_SEQ = 0
_SAFE_ID_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.:-]{0,127}$")
_UNSAFE_URL_RE = re.compile(r"^\s*(javascript:|vbscript:|data:\s*text/html)", re.IGNORECASE)
_PATH_TOKEN_RE = re.compile(r"([MmLlHhVvCcSsQqTtAaZz])|([-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?)")
_PATH_CMDS = frozenset("MmLlHhVvCcSsQqTtAaZz")


def _next_svg_id(prefix: str = "svgn") -> str:
    global _SVG_SEQ
    _SVG_SEQ += 1
    return f"{prefix}_{_SVG_SEQ}"


def _is_reactive(val: Any) -> bool:
    return isinstance(val, (State, Computed)) or callable(val)


def _resolve(val: Any) -> Any:
    if isinstance(val, (State, Computed)):
        return val.value
    if callable(val):
        return val()
    return val


def _finite(val: Any, name: str = "value") -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ValueError(f"Expected numeric {name}, got {val!r}")
    f = float(val)
    if not math.isfinite(f):
        raise ValueError(f"SVG {name} must be finite, got {val!r}")
    return f


def _validate_id(raw_id: str) -> str:
    if not _SAFE_ID_RE.match(raw_id):
        raise ValueError(f"Invalid SVG element ID: {raw_id!r}")
    return raw_id


def _validate_url(url: str) -> str:
    if _UNSAFE_URL_RE.search(url):
        raise ValueError(f"Unsafe SVG URL rejected: {url!r}")
    return url


def validate_svg_path_d(d: str) -> str:
    """Validate an SVG `d` path string contains only legal path commands and numbers."""
    text = d.strip()
    if not text:
        raise ValueError("SVG path 'd' cannot be empty.")
    pos = 0
    saw_cmd = False
    n = len(text)
    while pos < n:
        ch = text[pos]
        if ch.isspace() or ch == ",":
            pos += 1
            continue
        m = _PATH_TOKEN_RE.match(text, pos)
        if m is None:
            snippet = text[pos : pos + 16]
            raise ValueError(f"Malformed token in SVG path 'd' near pos {pos}: {snippet!r}")
        if m.group(1) is not None:
            if m.group(1) not in _PATH_CMDS:
                raise ValueError(f"Unsupported SVG path command: {m.group(1)!r}")
            saw_cmd = True
        elif not saw_cmd:
            raise ValueError("SVG path 'd' must start with a command letter (e.g. 'M').")
        pos = m.end()
    if not saw_cmd:
        raise ValueError("SVG path 'd' must contain at least one path command.")
    return text


_TRANS_FN_RE = re.compile(r"(matrix|translate|rotate|scale|skewX|skewY)\s*\(([^)]*)\)")


def parse_svg_transform(raw: Any) -> Matrix2D:
    """Parse an SVG `transform` attribute or `SVGTransform` into a `Matrix2D`."""
    if raw is None:
        return Matrix2D.identity()
    text = raw.to_str() if isinstance(raw, SVGTransform) else str(raw).strip()
    if not text:
        return Matrix2D.identity()
    mat = Matrix2D.identity()
    for kind, args_raw in _TRANS_FN_RE.findall(text):
        nums = [float(x) for x in re.split(r"[\s,]+", args_raw.strip()) if x]
        if kind == "translate" and nums:
            mat = mat.multiply(Matrix2D.translate(nums[0], nums[1] if len(nums) > 1 else 0.0))
        elif kind == "scale" and nums:
            mat = mat.multiply(Matrix2D.scale(nums[0], nums[1] if len(nums) > 1 else nums[0]))
        elif kind == "rotate" and nums:
            cx = nums[1] if len(nums) >= 3 else 0.0
            cy = nums[2] if len(nums) >= 3 else 0.0
            mat = mat.multiply(Matrix2D.rotate(nums[0], cx, cy))
        elif kind == "matrix" and len(nums) >= 6:
            mat = mat.multiply(Matrix2D(*nums[:6]))
        elif kind == "skewX" and nums:
            mat = mat.multiply(Matrix2D(1.0, 0.0, math.tan(math.radians(nums[0])), 1.0, 0.0, 0.0))
        elif kind == "skewY" and nums:
            mat = mat.multiply(Matrix2D(1.0, math.tan(math.radians(nums[0])), 0.0, 1.0, 0.0, 0.0))
    return mat


def _path_d_bounds(d_str: str) -> BBox:
    tokens = [m.group(0) for m in _PATH_TOKEN_RE.finditer(d_str or "")]
    if not tokens:
        return BBox(0.0, 0.0, 0.0, 0.0)
    pts: list[tuple[float, float]] = []
    cur_x = 0.0
    cur_y = 0.0
    start_x = 0.0
    start_y = 0.0
    idx = 0
    cmd = ""
    while idx < len(tokens):
        tk = tokens[idx]
        if tk in _PATH_CMDS:
            cmd = tk
            idx += 1
            if cmd in ("Z", "z"):
                cur_x, cur_y = start_x, start_y
                pts.append((cur_x, cur_y))
            continue
        if not cmd:
            break
        upper = cmd.upper()
        rel = cmd.islower()
        try:
            if upper in ("M", "L", "T"):
                nx, ny = float(tokens[idx]), float(tokens[idx + 1])
                idx += 2
                cur_x = cur_x + nx if rel else nx
                cur_y = cur_y + ny if rel else ny
                if upper == "M":
                    start_x, start_y = cur_x, cur_y
                    cmd = "l" if rel else "L"
                pts.append((cur_x, cur_y))
            elif upper == "H":
                nx = float(tokens[idx])
                idx += 1
                cur_x = cur_x + nx if rel else nx
                pts.append((cur_x, cur_y))
            elif upper == "V":
                ny = float(tokens[idx])
                idx += 1
                cur_y = cur_y + ny if rel else ny
                pts.append((cur_x, cur_y))
            elif upper == "C":
                vals = [float(tokens[idx + j]) for j in range(6)]
                idx += 6
                for j in (0, 2, 4):
                    px = cur_x + vals[j] if rel else vals[j]
                    py = cur_y + vals[j + 1] if rel else vals[j + 1]
                    pts.append((px, py))
                cur_x, cur_y = pts[-1]
            elif upper in ("S", "Q"):
                vals = [float(tokens[idx + j]) for j in range(4)]
                idx += 4
                for j in (0, 2):
                    px = cur_x + vals[j] if rel else vals[j]
                    py = cur_y + vals[j + 1] if rel else vals[j + 1]
                    pts.append((px, py))
                cur_x, cur_y = pts[-1]
            elif upper == "A":
                nx, ny = float(tokens[idx + 5]), float(tokens[idx + 6])
                idx += 7
                cur_x = cur_x + nx if rel else nx
                cur_y = cur_y + ny if rel else ny
                pts.append((cur_x, cur_y))
            else:
                idx += 1
        except (IndexError, ValueError):
            break
    if not pts:
        return BBox(0.0, 0.0, 0.0, 0.0)
    return BBox.from_extents(
        min(p[0] for p in pts),
        min(p[1] for p in pts),
        max(p[0] for p in pts),
        max(p[1] for p in pts),
    )


class SVGTransform:
    """Composable SVG transform builder (`translate(...) rotate(...) scale(...)`)."""

    def __init__(self, ops: Sequence[str] = ()) -> None:
        self._ops = list(ops)

    def translate(self, tx: float, ty: float = 0.0) -> SVGTransform:
        self._ops.append(f"translate({_finite(tx, 'tx'):g}, {_finite(ty, 'ty'):g})")
        return self

    def rotate(
        self, degrees: float, cx: float | None = None, cy: float | None = None
    ) -> SVGTransform:
        deg = _finite(degrees, "degrees")
        if cx is not None and cy is not None:
            self._ops.append(f"rotate({deg:g}, {_finite(cx, 'cx'):g}, {_finite(cy, 'cy'):g})")
        else:
            self._ops.append(f"rotate({deg:g})")
        return self

    def scale(self, sx: float, sy: float | None = None) -> SVGTransform:
        xs = _finite(sx, "sx")
        if sy is None:
            self._ops.append(f"scale({xs:g})")
        else:
            self._ops.append(f"scale({xs:g}, {_finite(sy, 'sy'):g})")
        return self

    def skew_x(self, degrees: float) -> SVGTransform:
        self._ops.append(f"skewX({_finite(degrees, 'degrees'):g})")
        return self

    def skew_y(self, degrees: float) -> SVGTransform:
        self._ops.append(f"skewY({_finite(degrees, 'degrees'):g})")
        return self

    def matrix(
        self, a: float, b: float, c: float, d: float, e: float, f: float
    ) -> SVGTransform:
        pairs = ((a, "a"), (b, "b"), (c, "c"), (d, "d"), (e, "e"), (f, "f"))
        vals = [_finite(v, n) for v, n in pairs]
        self._ops.append("matrix(" + ", ".join(f"{v:g}" for v in vals) + ")")
        return self

    def to_str(self) -> str:
        return " ".join(self._ops)

    def __str__(self) -> str:
        return self.to_str()


@dataclass(slots=True)
class SVGEvent:
    """Typed Python interaction event emitted from native SVG DOM elements."""

    name: str
    target_id: str
    client_x: float = 0.0
    client_y: float = 0.0
    svg_x: float = 0.0
    svg_y: float = 0.0
    delta_x: float = 0.0
    delta_y: float = 0.0
    button: int = 0
    buttons: int = 0
    pointer_id: int = 1
    pointer_type: str = "mouse"
    handle: str | None = None
    timestamp: float = 0.0
    key: str = ""
    code: str = ""
    shift_key: bool = False
    ctrl_key: bool = False
    alt_key: bool = False
    meta_key: bool = False
    target: SVGNode | None = None
    current_target: SVGNode | None = None
    svg: SVG | None = None
    _stop: bool = field(default=False, repr=False)
    _prevent: bool = field(default=False, repr=False)

    @property
    def propagation_stopped(self) -> bool:
        return self._stop

    @property
    def default_prevented(self) -> bool:
        return self._prevent

    def stop_propagation(self) -> None:
        self._stop = True

    def prevent_default(self) -> None:
        self._prevent = True


ReactiveAny = Any


def _format_points(val: Any) -> str:
    if isinstance(val, str):
        return val.strip()
    return " ".join(f"{_finite(p[0], 'x'):g},{_finite(p[1], 'y'):g}" for p in (val or ()))


class SVGNode:
    """Base Python-owned native SVG DOM node."""

    tag: str = "g"

    def __init__(
        self,
        *,
        id: str | None = None,
        fill: ReactiveAny = None,
        fill_opacity: ReactiveAny = None,
        fill_rule: ReactiveAny = None,
        stroke: ReactiveAny = None,
        stroke_width: ReactiveAny = None,
        stroke_opacity: ReactiveAny = None,
        stroke_linecap: ReactiveAny = None,
        stroke_linejoin: ReactiveAny = None,
        stroke_dasharray: ReactiveAny = None,
        stroke_dashoffset: ReactiveAny = None,
        vector_effect: ReactiveAny = None,
        opacity: ReactiveAny = None,
        visibility: ReactiveAny = None,
        transform: ReactiveAny = None,
        clip_path: ReactiveAny = None,
        mask: ReactiveAny = None,
        filter: ReactiveAny = None,
        class_name: ReactiveAny = None,
        style: dict[str, str | int | float] | None = None,
        role: str | None = None,
        aria_label: ReactiveAny = None,
        tab_index: int | None = None,
        cursor: str | None = None,
        locked: bool = False,
        name: str | None = None,
        z_index: int = 0,
        attrs: dict[str, Any] | None = None,
        on_click: Callable[..., Any] | None = None,
        on_double_click: Callable[..., Any] | None = None,
        on_pointer_down: Callable[..., Any] | None = None,
        on_pointer_up: Callable[..., Any] | None = None,
        on_pointer_cancel: Callable[..., Any] | None = None,
        on_pointer_move: Callable[..., Any] | None = None,
        on_pointer_enter: Callable[..., Any] | None = None,
        on_pointer_leave: Callable[..., Any] | None = None,
        on_wheel: Callable[..., Any] | None = None,
        on_key_down: Callable[..., Any] | None = None,
        on_focus: Callable[..., Any] | None = None,
        on_blur: Callable[..., Any] | None = None,
    ) -> None:
        self.id = _validate_id(id) if id is not None else _next_svg_id(self.tag.lower())
        self.locked = bool(locked)
        self.name = name
        self.z_index = int(z_index)
        self.parent: SVGNode | None = None
        self.raw_attrs: dict[str, Any] = {"id": self.id}
        self._referenced_defs: list[SVGNode] = []

        mapping = {
            "fill": fill,
            "fill-opacity": fill_opacity,
            "fill-rule": fill_rule,
            "stroke": stroke,
            "stroke-width": stroke_width,
            "stroke-opacity": stroke_opacity,
            "stroke-linecap": stroke_linecap,
            "stroke-linejoin": stroke_linejoin,
            "stroke-dasharray": stroke_dasharray,
            "stroke-dashoffset": stroke_dashoffset,
            "vector-effect": vector_effect,
            "opacity": opacity,
            "visibility": visibility,
            "transform": transform,
            "clip-path": clip_path,
            "mask": mask,
            "filter": filter,
            "class": class_name,
            "role": role,
            "aria-label": aria_label,
            "tabindex": tab_index,
        }
        for k, v in mapping.items():
            if v is not None:
                self.raw_attrs[k] = v

        merged_style = dict(validate_style(style) or {})
        if cursor:
            merged_style["cursor"] = cursor
        self.style: dict[str, str] | None = merged_style or None

        if attrs:
            for ak, av in attrs.items():
                if str(ak).lower().startswith("on"):
                    raise ValueError(
                        f"Inline SVG attribute {ak!r} forbidden; pass Python callback."
                    )
                self.raw_attrs[ak] = av

        self.children: list[SVGNode] = []
        self.text_content: ReactiveAny = None
        self._svg_owner: SVG | None = None
        self._node_scope: Scope | None = None

        self._events: dict[str, Callable[..., Any]] = {}
        for ev_name, fn in (
            ("click", on_click),
            ("dblclick", on_double_click),
            ("pointerdown", on_pointer_down),
            ("pointerup", on_pointer_up),
            ("pointercancel", on_pointer_cancel),
            ("pointermove", on_pointer_move),
            ("pointerenter", on_pointer_enter),
            ("pointerleave", on_pointer_leave),
            ("wheel", on_wheel),
            ("keydown", on_key_down),
            ("focus", on_focus),
            ("blur", on_blur),
        ):
            if fn is not None:
                self._events[ev_name] = fn

    def _serialize_attr_value(self, key: str, raw_val: Any) -> Any:
        val = _resolve(raw_val)
        if val is None:
            return None
        if isinstance(val, SVGResource):
            if val not in self._referenced_defs:
                self._referenced_defs.append(val)
            return val.ref
        if isinstance(val, SVGTransform):
            return val.to_str()
        if isinstance(val, (list, tuple)) and key == "points":
            return _format_points(val)
        if key in ("href", "xlink:href"):
            return _validate_url(str(val))
        return val

    def _register_subtree(self, owner: SVG) -> None:
        self._svg_owner = owner
        owner._node_registry[self.id] = self
        for val in self.raw_attrs.values():
            resolved = val if isinstance(val, SVGResource) else (
                val.peek() if isinstance(val, State) else None
            )
            if isinstance(resolved, SVGResource):
                owner._ensure_def(resolved)
        for ch in self.children:
            ch.parent = self
            ch._register_subtree(owner)

    def _touch_scene_owner(self) -> None:
        if getattr(self, "tag", None) == "svg" and hasattr(self, "_scene_version"):
            self._scene_version += 1  # type: ignore[attr-defined]
            return
        owner = self._svg_owner
        if owner is not None:
            owner._scene_version += 1
            return
        cur = self.parent
        while cur is not None:
            if getattr(cur, "tag", None) == "svg" and hasattr(cur, "_scene_version"):
                cur._scene_version += 1
                return
            cur = cur.parent

    def set_attr(self, key: str, value: Any) -> None:
        """Update an attribute cleanly and emit a surgical SVG DOM patch if mounted."""
        if str(key).lower().startswith("on"):
            raise ValueError(f"Inline SVG attribute {key!r} forbidden; pass Python callback.")
        if key not in ("fill", "stroke", "opacity", "fill-opacity", "stroke-opacity", "class"):
            self._touch_scene_owner()
        if value is None:
            self.raw_attrs.pop(key, None)
            if self._svg_owner is not None:
                self._svg_owner._emit_attr(self.id, key, None)
            return
        self.raw_attrs[key] = value
        if self._svg_owner is not None:
            ser = self._serialize_attr_value(key, value)
            if isinstance(value, SVGResource):
                self._svg_owner._ensure_def(value)
            self._svg_owner._emit_attr(self.id, key, ser)

    def set_attrs(self, mapping: dict[str, Any]) -> None:
        for k, v in mapping.items():
            self.set_attr(k, v)

    def local_matrix(self) -> Matrix2D:
        return parse_svg_transform(_resolve(self.raw_attrs.get("transform")))

    def parent_world_matrix(self) -> Matrix2D:
        mat = Matrix2D.identity()
        chain: list[SVGNode] = []
        cur = self.parent
        while cur is not None and cur.tag != "svg":
            chain.append(cur)
            cur = cur.parent
        for ancestor in reversed(chain):
            mat = mat.multiply(ancestor.local_matrix())
        return mat

    def world_matrix(self) -> Matrix2D:
        return self.parent_world_matrix().multiply(self.local_matrix())

    def local_bounds(self) -> BBox:
        return BBox(0.0, 0.0, 0.0, 0.0)

    def world_bounds(self) -> BBox:
        return self.local_bounds().transformed(self.world_matrix())

    def contains_local_point(self, lx: float, ly: float, *, tolerance: float = 4.0) -> bool:
        return self.local_bounds().contains_point(lx, ly, tolerance=tolerance)

    def hit_test_point(
        self, wx: float, wy: float, *, skip_locked: bool = False
    ) -> SVGNode | None:
        if skip_locked and self.locked:
            return None
        vis = _resolve(self.raw_attrs.get("visibility", "visible"))
        if vis in ("hidden", "collapse") or _resolve(self.raw_attrs.get("display")) == "none":
            return None
        try:
            lx, ly = self.local_matrix().invert_point(wx, wy)
        except ZeroDivisionError:
            return None
        for ch in reversed(self.children):
            hit = ch.hit_test_point(lx, ly, skip_locked=skip_locked)
            if hit is not None:
                return hit
        if self.children:
            return None
        return self if self.contains_local_point(lx, ly) else None

    def _unregister_subtree(self, owner: SVG) -> None:
        if self._node_scope is not None:
            self._node_scope.dispose()
            self._node_scope = None
        owner._node_registry.pop(self.id, None)
        self._svg_owner = None
        for ch in self.children:
            ch._unregister_subtree(owner)

    def to_dict(self) -> dict[str, Any]:
        attrs_out: dict[str, Any] = {}
        for k, raw_val in self.raw_attrs.items():
            ser = self._serialize_attr_value(k, raw_val)
            if ser is not None:
                attrs_out[k] = ser
        out: dict[str, Any] = {
            "id": self.id,
            "tag": self.tag,
            "attrs": attrs_out,
            "children": [c.to_dict() for c in self.children],
        }
        if self.style:
            out["style"] = dict(self.style)
        if self.text_content is not None:
            out["text"] = str(_resolve(self.text_content) or "")
        return out


class SVGResource(SVGNode):
    """Base for `<defs>` resources referenced via `url(#id)`."""

    @property
    def ref(self) -> str:
        return f"url(#{self.id})"


class SVGStop(SVGNode):
    tag = "stop"

    def __init__(
        self,
        offset: str | float = "0%",
        stop_color: ReactiveAny = "#000000",
        stop_opacity: ReactiveAny = None,
        *,
        attrs: dict[str, Any] | None = None,
        id: str | None = None,
    ) -> None:
        extra = dict(attrs or {})
        offset_str = (
            f"{offset * 100:g}%"
            if isinstance(offset, float) and offset <= 1.0
            else str(offset)
        )
        extra.setdefault("offset", offset_str)
        extra.setdefault("stop-color", stop_color)
        if stop_opacity is not None:
            extra["stop-opacity"] = str(stop_opacity)
        super().__init__(id=id, attrs=extra)


class LinearGradient(SVGResource):
    tag = "linearGradient"

    def __init__(
        self,
        *,
        id: str | None = None,
        x1: str | float = "0%",
        y1: str | float = "0%",
        x2: str | float = "100%",
        y2: str | float = "0%",
        gradient_units: str = "objectBoundingBox",
        stops: Sequence[tuple[Any, ...]] = ((0.0, "#8B5CF6"), (1.0, "#22C55E")),
        attrs: dict[str, Any] | None = None,
    ) -> None:
        merged = {
            "x1": str(x1),
            "y1": str(y1),
            "x2": str(x2),
            "y2": str(y2),
            "gradientUnits": gradient_units,
            **(attrs or {}),
        }
        super().__init__(id=id or _next_svg_id("lg"), attrs=merged)
        for st in stops:
            off, col = st[0], st[1]
            op = st[2] if len(st) > 2 else None
            self.children.append(SVGStop(offset=off, stop_color=col, stop_opacity=op))


class RadialGradient(SVGResource):
    tag = "radialGradient"

    def __init__(
        self,
        *,
        id: str | None = None,
        cx: str | float = "50%",
        cy: str | float = "50%",
        r: str | float = "50%",
        fx: str | float | None = None,
        fy: str | float | None = None,
        gradient_units: str = "objectBoundingBox",
        stops: Sequence[tuple[Any, ...]] = ((0.0, "#8B5CF6"), (1.0, "#1E1B4B")),
        attrs: dict[str, Any] | None = None,
    ) -> None:
        merged: dict[str, Any] = {
            "cx": str(cx),
            "cy": str(cy),
            "r": str(r),
            "gradientUnits": gradient_units,
            **(attrs or {}),
        }
        if fx is not None:
            merged["fx"] = str(fx)
        if fy is not None:
            merged["fy"] = str(fy)
        super().__init__(id=id or _next_svg_id("rg"), attrs=merged)
        for st in stops:
            off, col = st[0], st[1]
            op = st[2] if len(st) > 2 else None
            self.children.append(SVGStop(offset=off, stop_color=col, stop_opacity=op))


class Pattern(SVGResource):
    tag = "pattern"

    def __init__(
        self,
        *children: SVGNode,
        id: str | None = None,
        width: float | str = 20,
        height: float | str = 20,
        pattern_units: str = "userSpaceOnUse",
        attrs: dict[str, Any] | None = None,
    ) -> None:
        merged = {
            "width": str(width),
            "height": str(height),
            "patternUnits": pattern_units,
            **(attrs or {}),
        }
        super().__init__(id=id or _next_svg_id("pat"), attrs=merged)
        self.children = list(children)


class SVGClipPath(SVGResource):
    tag = "clipPath"

    def __init__(
        self,
        *children: SVGNode,
        id: str | None = None,
        clip_path_units: str = "userSpaceOnUse",
        attrs: dict[str, Any] | None = None,
    ) -> None:
        merged = {"clipPathUnits": clip_path_units, **(attrs or {})}
        super().__init__(id=id or _next_svg_id("clip"), attrs=merged)
        self.children = list(children)


ClipPath = SVGClipPath


class SVGMask(SVGResource):
    tag = "mask"

    def __init__(
        self,
        *children: SVGNode,
        id: str | None = None,
        mask_units: str = "objectBoundingBox",
        attrs: dict[str, Any] | None = None,
    ) -> None:
        merged = {"maskUnits": mask_units, **(attrs or {})}
        super().__init__(id=id or _next_svg_id("mask"), attrs=merged)
        self.children = list(children)


Mask = SVGMask


class Filter(SVGResource):
    """Common curated SVG filter effects (blur, drop shadow, opacity, color matrix)."""

    tag = "filter"

    def __init__(
        self,
        *,
        id: str | None = None,
        blur: float | None = None,
        drop_shadow: tuple[float, float, float, str] | None = None,
        opacity: float | None = None,
        color_matrix: str | None = None,
    ) -> None:
        super().__init__(id=id or _next_svg_id("flt"))
        if blur is not None:
            self.children.append(
                SVGElement("feGaussianBlur", attrs={"stdDeviation": str(_finite(blur, "blur"))})
            )
        if drop_shadow is not None:
            dx, dy, dev, col = drop_shadow
            self.children.append(
                SVGElement(
                    "feDropShadow",
                    attrs={
                        "dx": str(_finite(dx, "dx")),
                        "dy": str(_finite(dy, "dy")),
                        "stdDeviation": str(_finite(dev, "stdDeviation")),
                        "flood-color": str(col),
                    },
                )
            )
        if opacity is not None:
            func = SVGElement(
                "feFuncA", attrs={"type": "linear", "slope": str(_finite(opacity, "opacity"))}
            )
            self.children.append(SVGElement("feComponentTransfer", func))
        if color_matrix is not None:
            self.children.append(
                SVGElement("feColorMatrix", attrs={"type": "matrix", "values": str(color_matrix)})
            )


class SVGElement(SVGNode):
    """Generic allowlisted SVG node used internally for filter primitives or imported nodes."""

    def __init__(
        self,
        tag_name: str,
        *children: SVGNode,
        text: str | None = None,
        **kwargs: Any,
    ) -> None:
        self.tag = tag_name
        super().__init__(**kwargs)
        self.children = list(children)
        if text is not None:
            self.text_content = text


class Title(SVGNode):
    tag = "title"

    def __init__(self, text: ReactiveAny, *, id: str | None = None) -> None:
        super().__init__(id=id)
        self.text_content = text


class Desc(SVGNode):
    tag = "desc"

    def __init__(self, text: ReactiveAny, *, id: str | None = None) -> None:
        super().__init__(id=id)
        self.text_content = text


class SVGDefs(SVGNode):
    tag = "defs"

    def __init__(self, *children: SVGNode, id: str | None = None) -> None:
        super().__init__(id=id or _next_svg_id("defs"))
        self.children = list(children)

    def add(self, *nodes: SVGNode) -> None:
        for node in nodes:
            if not any(existing.id == node.id for existing in self.children):
                self.children.append(node)
                if self._svg_owner is not None:
                    self._svg_owner._emit_live_insert(self, node, len(self.children) - 1)


Defs = SVGDefs


class _SVGContainerMixin:
    children: list[SVGNode]
    _svg_owner: SVG | None

    def add(self, *nodes: SVGNode) -> SVGNode | None:
        last: SVGNode | None = None
        for node in nodes:
            self.children.append(node)
            if isinstance(self, SVGNode):
                node.parent = self
                self._touch_scene_owner()
                if self._svg_owner is not None:
                    self._svg_owner._emit_live_insert(self, node, len(self.children) - 1)
            last = node
        return last

    def insert(self, index: int, node: SVGNode) -> SVGNode:
        idx = max(0, min(index, len(self.children)))
        self.children.insert(idx, node)
        if isinstance(self, SVGNode):
            node.parent = self
            self._touch_scene_owner()
            if self._svg_owner is not None:
                self._svg_owner._emit_live_insert(self, node, idx)
        return node

    def remove(self, node_or_id: SVGNode | str) -> bool:
        tid = node_or_id.id if isinstance(node_or_id, SVGNode) else str(node_or_id)
        for idx, ch in enumerate(self.children):
            if ch.id == tid:
                self.children.pop(idx)
                ch.parent = None
                if isinstance(self, SVGNode):
                    self._touch_scene_owner()
                    if self._svg_owner is not None:
                        self._svg_owner._emit_live_remove(ch)
                return True
        return False

    def clear(self) -> None:
        for ch in list(self.children):
            self.remove(ch)


class SVGGroup(_SVGContainerMixin, SVGNode):
    tag = "g"

    def __init__(self, *children: SVGNode, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.children = list(children)
        for ch in self.children:
            ch.parent = self

    def local_bounds(self) -> BBox:
        boxes = [ch.local_bounds().transformed(ch.local_matrix()) for ch in self.children]
        u = BBox.union_all(boxes)
        return u if u is not None else BBox(0.0, 0.0, 0.0, 0.0)


Group = SVGGroup


class Rect(SVGNode):
    tag = "rect"

    def __init__(
        self,
        x: ReactiveAny = 0,
        y: ReactiveAny = 0,
        width: ReactiveAny = 100,
        height: ReactiveAny = 100,
        *,
        rx: ReactiveAny = None,
        ry: ReactiveAny = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.raw_attrs["x"] = x
        self.raw_attrs["y"] = y
        self.raw_attrs["width"] = width
        self.raw_attrs["height"] = height
        if rx is not None:
            self.raw_attrs["rx"] = rx
        if ry is not None:
            self.raw_attrs["ry"] = ry

    def local_bounds(self) -> BBox:
        x = float(_resolve(self.raw_attrs.get("x", 0)))
        y = float(_resolve(self.raw_attrs.get("y", 0)))
        w = float(_resolve(self.raw_attrs.get("width", 0)))
        h = float(_resolve(self.raw_attrs.get("height", 0)))
        return BBox.from_extents(x, y, x + w, y + h)


class Circle(SVGNode):
    tag = "circle"

    def __init__(
        self,
        cx: ReactiveAny = 0,
        cy: ReactiveAny = 0,
        r: ReactiveAny = 50,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.raw_attrs["cx"] = cx
        self.raw_attrs["cy"] = cy
        self.raw_attrs["r"] = r

    def local_bounds(self) -> BBox:
        cx = float(_resolve(self.raw_attrs.get("cx", 0)))
        cy = float(_resolve(self.raw_attrs.get("cy", 0)))
        r = abs(float(_resolve(self.raw_attrs.get("r", 0))))
        return BBox(cx - r, cy - r, r * 2.0, r * 2.0)

    def contains_local_point(self, lx: float, ly: float, *, tolerance: float = 4.0) -> bool:
        cx = float(_resolve(self.raw_attrs.get("cx", 0)))
        cy = float(_resolve(self.raw_attrs.get("cy", 0)))
        r = abs(float(_resolve(self.raw_attrs.get("r", 0)))) + tolerance * 0.25
        return ((lx - cx) ** 2 + (ly - cy) ** 2) <= (r * r)


class Ellipse(SVGNode):
    tag = "ellipse"

    def __init__(
        self,
        cx: ReactiveAny = 0,
        cy: ReactiveAny = 0,
        rx: ReactiveAny = 60,
        ry: ReactiveAny = 40,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.raw_attrs["cx"] = cx
        self.raw_attrs["cy"] = cy
        self.raw_attrs["rx"] = rx
        self.raw_attrs["ry"] = ry

    def local_bounds(self) -> BBox:
        cx = float(_resolve(self.raw_attrs.get("cx", 0)))
        cy = float(_resolve(self.raw_attrs.get("cy", 0)))
        rx = abs(float(_resolve(self.raw_attrs.get("rx", 0))))
        ry = abs(float(_resolve(self.raw_attrs.get("ry", 0))))
        return BBox(cx - rx, cy - ry, rx * 2.0, ry * 2.0)

    def contains_local_point(self, lx: float, ly: float, *, tolerance: float = 4.0) -> bool:
        cx = float(_resolve(self.raw_attrs.get("cx", 0)))
        cy = float(_resolve(self.raw_attrs.get("cy", 0)))
        rx = max(1e-6, abs(float(_resolve(self.raw_attrs.get("rx", 0)))))
        ry = max(1e-6, abs(float(_resolve(self.raw_attrs.get("ry", 0)))))
        return (((lx - cx) / rx) ** 2 + ((ly - cy) / ry) ** 2) <= 1.0


class Line(SVGNode):
    tag = "line"

    def __init__(
        self,
        x1: ReactiveAny = 0,
        y1: ReactiveAny = 0,
        x2: ReactiveAny = 100,
        y2: ReactiveAny = 100,
        *,
        stroke: ReactiveAny = "#111827",
        stroke_width: ReactiveAny = 2,
        **kwargs: Any,
    ) -> None:
        super().__init__(stroke=stroke, stroke_width=stroke_width, **kwargs)
        self.raw_attrs["x1"] = x1
        self.raw_attrs["y1"] = y1
        self.raw_attrs["x2"] = x2
        self.raw_attrs["y2"] = y2

    def local_bounds(self) -> BBox:
        x1 = float(_resolve(self.raw_attrs.get("x1", 0)))
        y1 = float(_resolve(self.raw_attrs.get("y1", 0)))
        x2 = float(_resolve(self.raw_attrs.get("x2", 0)))
        y2 = float(_resolve(self.raw_attrs.get("y2", 0)))
        pad = max(2.0, float(_resolve(self.raw_attrs.get("stroke-width", 2))) * 0.5)
        return BBox.from_extents(
            min(x1, x2) - pad,
            min(y1, y2) - pad,
            max(x1, x2) + pad,
            max(y1, y2) + pad,
        )

    def contains_local_point(self, lx: float, ly: float, *, tolerance: float = 4.0) -> bool:
        x1 = float(_resolve(self.raw_attrs.get("x1", 0)))
        y1 = float(_resolve(self.raw_attrs.get("y1", 0)))
        x2 = float(_resolve(self.raw_attrs.get("x2", 0)))
        y2 = float(_resolve(self.raw_attrs.get("y2", 0)))
        dx, dy = x2 - x1, y2 - y1
        seg2 = dx * dx + dy * dy
        if seg2 <= 1e-12:
            dist = math.hypot(lx - x1, ly - y1)
        else:
            t = max(0.0, min(1.0, ((lx - x1) * dx + (ly - y1) * dy) / seg2))
            dist = math.hypot(lx - (x1 + t * dx), ly - (y1 + t * dy))
        sw_tol = float(_resolve(self.raw_attrs.get("stroke-width", 2))) * 0.5 + 2.0
        return dist <= max(tolerance, sw_tol)


def _parse_points_list(raw: Any) -> list[tuple[float, float]]:
    if isinstance(raw, str):
        nums = [float(x) for x in re.split(r"[\s,]+", raw.strip()) if x]
        return [(nums[i], nums[i + 1]) for i in range(0, len(nums) - 1, 2)]
    return [(float(p[0]), float(p[1])) for p in (raw or ())]


class Polyline(SVGNode):
    tag = "polyline"

    def __init__(
        self,
        points: ReactiveAny = (),
        *,
        fill: ReactiveAny = "none",
        stroke: ReactiveAny = "#111827",
        stroke_width: ReactiveAny = 2,
        **kwargs: Any,
    ) -> None:
        super().__init__(fill=fill, stroke=stroke, stroke_width=stroke_width, **kwargs)
        self.raw_attrs["points"] = points if _is_reactive(points) else _format_points(points)

    def local_bounds(self) -> BBox:
        pts = _parse_points_list(_resolve(self.raw_attrs.get("points")))
        if not pts:
            return BBox(0.0, 0.0, 0.0, 0.0)
        return BBox.from_extents(
            min(p[0] for p in pts), min(p[1] for p in pts),
            max(p[0] for p in pts), max(p[1] for p in pts),
        )


class Polygon(SVGNode):
    tag = "polygon"

    def __init__(
        self,
        points: ReactiveAny = (),
        *,
        fill: ReactiveAny = "#8B5CF6",
        **kwargs: Any,
    ) -> None:
        super().__init__(fill=fill, **kwargs)
        self.raw_attrs["points"] = points if _is_reactive(points) else _format_points(points)

    def local_bounds(self) -> BBox:
        pts = _parse_points_list(_resolve(self.raw_attrs.get("points")))
        if not pts:
            return BBox(0.0, 0.0, 0.0, 0.0)
        return BBox.from_extents(
            min(p[0] for p in pts), min(p[1] for p in pts),
            max(p[0] for p in pts), max(p[1] for p in pts),
        )


class Path(SVGNode):
    """Native SVG `<path>` with validated `d` attribute and fluent path command builder."""

    tag = "path"

    def __init__(
        self,
        d: ReactiveAny = None,
        *,
        fill: ReactiveAny = "none",
        stroke: ReactiveAny = "#111827",
        stroke_width: ReactiveAny = 2,
        **kwargs: Any,
    ) -> None:
        super().__init__(fill=fill, stroke=stroke, stroke_width=stroke_width, **kwargs)
        self._commands: list[str] = []
        if d is not None:
            if _is_reactive(d):
                self.raw_attrs["d"] = d
            else:
                self.raw_attrs["d"] = validate_svg_path_d(str(d))

    def _push_cmd(self, cmd: str) -> Path:
        self._commands.append(cmd)
        new_d = " ".join(self._commands)
        self.raw_attrs["d"] = new_d
        self._touch_scene_owner()
        if self._svg_owner is not None:
            self._svg_owner._emit_attr(self.id, "d", new_d)
        return self

    def move_to(self, x: float, y: float, *, relative: bool = False) -> Path:
        op = "m" if relative else "M"
        return self._push_cmd(f"{op} {_finite(x, 'x'):g} {_finite(y, 'y'):g}")

    def line_to(self, x: float, y: float, *, relative: bool = False) -> Path:
        op = "l" if relative else "L"
        return self._push_cmd(f"{op} {_finite(x, 'x'):g} {_finite(y, 'y'):g}")

    def hline_to(self, x: float, *, relative: bool = False) -> Path:
        op = "h" if relative else "H"
        return self._push_cmd(f"{op} {_finite(x, 'x'):g}")

    def vline_to(self, y: float, *, relative: bool = False) -> Path:
        op = "v" if relative else "V"
        return self._push_cmd(f"{op} {_finite(y, 'y'):g}")

    def bezier_to(
        self,
        cp1x: float,
        cp1y: float,
        cp2x: float,
        cp2y: float,
        x: float,
        y: float,
        *,
        relative: bool = False,
    ) -> Path:
        op = "c" if relative else "C"
        vals = [_finite(v) for v in (cp1x, cp1y, cp2x, cp2y, x, y)]
        return self._push_cmd(
            f"{op} {vals[0]:g} {vals[1]:g}, {vals[2]:g} {vals[3]:g}, {vals[4]:g} {vals[5]:g}"
        )

    def smooth_bezier_to(
        self, cp2x: float, cp2y: float, x: float, y: float, *, relative: bool = False
    ) -> Path:
        op = "s" if relative else "S"
        vals = [_finite(v) for v in (cp2x, cp2y, x, y)]
        return self._push_cmd(f"{op} {vals[0]:g} {vals[1]:g}, {vals[2]:g} {vals[3]:g}")

    def quadratic_to(
        self, cpx: float, cpy: float, x: float, y: float, *, relative: bool = False
    ) -> Path:
        op = "q" if relative else "Q"
        vals = [_finite(v) for v in (cpx, cpy, x, y)]
        return self._push_cmd(f"{op} {vals[0]:g} {vals[1]:g}, {vals[2]:g} {vals[3]:g}")

    def smooth_quadratic_to(self, x: float, y: float, *, relative: bool = False) -> Path:
        op = "t" if relative else "T"
        return self._push_cmd(f"{op} {_finite(x, 'x'):g} {_finite(y, 'y'):g}")

    def arc_to(
        self,
        rx: float,
        ry: float,
        x_axis_rotation: float,
        large_arc: bool,
        sweep: bool,
        x: float,
        y: float,
        *,
        relative: bool = False,
    ) -> Path:
        rxv = _finite(rx, "rx")
        ryv = _finite(ry, "ry")
        if rxv < 0 or ryv < 0:
            raise ValueError("SVG arc radii rx and ry must be non-negative.")
        op = "a" if relative else "A"
        la = 1 if large_arc else 0
        sw = 1 if sweep else 0
        rot = _finite(x_axis_rotation, "x_axis_rotation")
        return self._push_cmd(
            f"{op} {rxv:g} {ryv:g} {rot:g} {la} {sw} {_finite(x, 'x'):g} {_finite(y, 'y'):g}"
        )

    def close(self, *, relative: bool = False) -> Path:
        return self._push_cmd("z" if relative else "Z")

    @property
    def d(self) -> str:
        return str(_resolve(self.raw_attrs.get("d", "")))

    def local_bounds(self) -> BBox:
        return _path_d_bounds(self.d)


class TextSpan(SVGNode):
    tag = "tspan"

    def __init__(
        self,
        text: ReactiveAny = "",
        *,
        x: ReactiveAny = None,
        y: ReactiveAny = None,
        dx: ReactiveAny = None,
        dy: ReactiveAny = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.text_content = text
        for k, v in (("x", x), ("y", y), ("dx", dx), ("dy", dy)):
            if v is not None:
                self.raw_attrs[k] = v


class Text(SVGNode):
    tag = "text"

    def __init__(
        self,
        text: ReactiveAny = "",
        *spans: SVGNode,
        x: ReactiveAny = 0,
        y: ReactiveAny = 0,
        font_size: ReactiveAny = 16,
        font_family: ReactiveAny = "system-ui, -apple-system, sans-serif",
        font_weight: ReactiveAny = None,
        text_anchor: ReactiveAny = None,
        dominant_baseline: ReactiveAny = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.raw_attrs["x"] = x
        self.raw_attrs["y"] = y
        if font_size is not None:
            self.raw_attrs["font-size"] = font_size
        if font_family is not None:
            self.raw_attrs["font-family"] = font_family
        if font_weight is not None:
            self.raw_attrs["font-weight"] = font_weight
        if text_anchor is not None:
            self.raw_attrs["text-anchor"] = text_anchor
        if dominant_baseline is not None:
            self.raw_attrs["dominant-baseline"] = dominant_baseline
        self.children = list(spans)
        if text is not None and (text != "" or not spans):
            self.text_content = text

    def local_bounds(self) -> BBox:
        x = float(_resolve(self.raw_attrs.get("x", 0)))
        y = float(_resolve(self.raw_attrs.get("y", 0)))
        fs = float(_resolve(self.raw_attrs.get("font-size", 16)))
        txt = str(_resolve(self.text_content) or "")
        return BBox(x, y - fs, max(12.0, len(txt) * fs * 0.58), fs * 1.3)


class Image(SVGNode):
    tag = "image"

    def __init__(
        self,
        href: str,
        x: ReactiveAny = 0,
        y: ReactiveAny = 0,
        width: ReactiveAny = 100,
        height: ReactiveAny = 100,
        *,
        preserve_aspect_ratio: str = "xMidYMid meet",
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.raw_attrs["href"] = _validate_url(href)
        self.raw_attrs["x"] = x
        self.raw_attrs["y"] = y
        self.raw_attrs["width"] = width
        self.raw_attrs["height"] = height
        self.raw_attrs["preserveAspectRatio"] = preserve_aspect_ratio

    def local_bounds(self) -> BBox:
        x = float(_resolve(self.raw_attrs.get("x", 0)))
        y = float(_resolve(self.raw_attrs.get("y", 0)))
        w = float(_resolve(self.raw_attrs.get("width", 100)))
        h = float(_resolve(self.raw_attrs.get("height", 100)))
        return BBox.from_extents(x, y, x + w, y + h)


class SVG(_SVGContainerMixin, SVGNode):
    """PyFront-owned reactive native SVG document component."""

    tag = "svg"

    def __init__(
        self,
        *children: SVGNode,
        id: str | None = None,
        width: int | float | str | None = 800,
        height: int | float | str | None = 500,
        view_box: str | None = None,
        preserve_aspect_ratio: str = "xMidYMid meet",
        responsive: bool = False,
        pointer_throttle_ms: int = 16,
        title: str | None = None,
        description: str | None = None,
        role: str = "img",
        aria_label: str | None = None,
        tab_index: int | None = None,
        class_name: str | None = None,
        style: dict[str, str | int | float] | None = None,
        test_id: str | None = None,
        key: str | None = None,
        **kwargs: Any,
    ) -> None:
        self.defs = SVGDefs()
        self.extra_attrs: dict[str, Any] = {}
        self.responsive = responsive
        self.pointer_throttle_ms = max(0, int(pointer_throttle_ms))
        self.test_id = test_id
        self.key = key

        super().__init__(
            id=id or _next_svg_id("svg"),
            class_name=class_name,
            style=style,
            role=role,
            aria_label=aria_label,
            tab_index=tab_index,
            **kwargs,
        )
        if not responsive and width is not None:
            self.raw_attrs["width"] = str(width)
        if not responsive and height is not None:
            self.raw_attrs["height"] = str(height)
        if (
            responsive
            and view_box is None
            and isinstance(width, (int, float))
            and isinstance(height, (int, float))
        ):
            view_box = f"0 0 {width:g} {height:g}"
        if view_box is not None:
            self.raw_attrs["viewBox"] = view_box
        self.raw_attrs["preserveAspectRatio"] = preserve_aspect_ratio

        self._node_registry: dict[str, SVGNode] = {self.id: self, self.defs.id: self.defs}
        self._root_scope: Scope | None = None
        self._mounted_root_id: str | None = None
        self._emit_patch_cb: Callable[[dict[str, Any]], None] | None = None
        self._scene_version: int = 0
        self.children: list[SVGNode] = []
        if title:
            self.children.append(Title(title))
        if description:
            self.children.append(Desc(description))
        for ch in children:
            if isinstance(ch, SVGDefs):
                for dch in ch.children:
                    dch.parent = self.defs
                    self.defs.add(dch)
            elif isinstance(ch, SVGResource):
                ch.parent = self.defs
                self.defs.add(ch)
            else:
                ch.parent = self
                self.children.append(ch)

    def find_node(self, node_id: str) -> SVGNode | None:
        return self._node_registry.get(node_id)

    def set_view_box(self, x: float, y: float, width: float, height: float) -> None:
        self.set_attr("viewBox", f"{x:g} {y:g} {width:g} {height:g}")

    def on_pointer_down(self, fn: Callable[..., Any]) -> Callable[..., Any]:
        self._events["pointerdown"] = fn
        return fn

    def on_pointer_move(self, fn: Callable[..., Any]) -> Callable[..., Any]:
        self._events["pointermove"] = fn
        return fn

    def on_pointer_up(self, fn: Callable[..., Any]) -> Callable[..., Any]:
        self._events["pointerup"] = fn
        return fn

    def on_pointer_cancel(self, fn: Callable[..., Any]) -> Callable[..., Any]:
        self._events["pointercancel"] = fn
        return fn

    def on_wheel(self, fn: Callable[..., Any]) -> Callable[..., Any]:
        self._events["wheel"] = fn
        return fn

    def on_key_down(self, fn: Callable[..., Any]) -> Callable[..., Any]:
        self._events["keydown"] = fn
        return fn

    def _ensure_def(self, resource: SVGResource) -> None:
        if not any(existing.id == resource.id for existing in self.defs.children):
            self.defs.children.append(resource)
            resource._register_subtree(self)
            if self._root_scope is not None:
                self._bind_node_effects(resource, self._root_scope)
            if self._mounted_root_id is not None and self._emit_patch_cb is not None:
                self._emit_patch_cb(
                    {
                        "op": "svg_insert",
                        "svg_id": self._mounted_root_id,
                        "parent_id": self.defs.id,
                        "index": len(self.defs.children) - 1,
                        "node": resource.to_dict(),
                    }
                )

    def _emit_attr(self, target_id: str, attr: str, value: Any) -> None:
        if attr not in ("fill", "stroke", "opacity", "fill-opacity", "stroke-opacity", "class"):
            self._scene_version += 1
        if self._mounted_root_id is not None and self._emit_patch_cb is not None:
            self._emit_patch_cb(
                {
                    "op": "svg_set_attr",
                    "svg_id": self._mounted_root_id,
                    "target_id": target_id,
                    "attr": attr,
                    "value": value,
                }
            )

    def _emit_live_insert(self, parent: SVGNode, child: SVGNode, index: int) -> None:
        child._register_subtree(self)
        if self._root_scope is not None:
            self._bind_node_effects(child, self._root_scope)
        if self._mounted_root_id is not None and self._emit_patch_cb is not None:
            self._emit_patch_cb(
                {
                    "op": "svg_insert",
                    "svg_id": self._mounted_root_id,
                    "parent_id": parent.id,
                    "index": index,
                    "node": child.to_dict(),
                }
            )

    def _emit_live_remove(self, child: SVGNode) -> None:
        cid = child.id
        child._unregister_subtree(self)
        if self._mounted_root_id is not None and self._emit_patch_cb is not None:
            self._emit_patch_cb(
                {
                    "op": "svg_remove",
                    "svg_id": self._mounted_root_id,
                    "target_id": cid,
                }
            )

    def _bind_node_effects(self, node: SVGNode, parent_scope: Scope) -> None:
        reactive_attrs = [(k, v) for k, v in node.raw_attrs.items() if _is_reactive(v)]
        reactive_text = node.text_content is not None and _is_reactive(node.text_content)
        if reactive_attrs or reactive_text:
            node_scope = parent_scope.create_child()
            node._node_scope = node_scope
            with use_scope(node_scope):
                for attr_key, raw_val in reactive_attrs:
                    first = True

                    def _watch_attr(
                        n: SVGNode = node, k: str = attr_key, src: Any = raw_val
                    ) -> None:
                        nonlocal first
                        val = n._serialize_attr_value(k, src)
                        if first:
                            first = False
                            return
                        if isinstance(src, (State, Computed)) or callable(src):
                            res = _resolve(src)
                            if isinstance(res, SVGResource):
                                self._ensure_def(res)
                        self._emit_attr(n.id, k, val)

                    Effect(_watch_attr)

                if reactive_text:
                    first_t = True

                    def _watch_text(n: SVGNode = node, src: Any = node.text_content) -> None:
                        nonlocal first_t
                        txt = str(_resolve(src) or "")
                        if first_t:
                            first_t = False
                            return
                        if self._mounted_root_id is not None and self._emit_patch_cb is not None:
                            self._emit_patch_cb(
                                {
                                    "op": "svg_set_text",
                                    "svg_id": self._mounted_root_id,
                                    "target_id": n.id,
                                    "value": txt,
                                }
                            )

                    Effect(_watch_text)

        child_parent = node._node_scope or parent_scope
        for ch in node.children:
            self._bind_node_effects(ch, child_parent)

    def to_dict(self, *, include_xmlns: bool = False, register: bool = True) -> dict[str, Any]:
        if register:
            self._register_subtree(self)
        attrs_out: dict[str, Any] = {}
        if include_xmlns:
            attrs_out["xmlns"] = "http://www.w3.org/2000/svg"
        raw_items = (
            {**self.raw_attrs, **self.extra_attrs}.items()
            if self.extra_attrs
            else self.raw_attrs.items()
        )
        for k, raw_val in raw_items:
            ser = self._serialize_attr_value(k, raw_val)
            if ser is not None:
                attrs_out[k] = ser
        child_dicts: list[dict[str, Any]] = []
        if self.defs.children:
            child_dicts.append(self.defs.to_dict())
        for ch in self.children:
            child_dicts.append(ch.to_dict())
        out: dict[str, Any] = {
            "id": self.id,
            "tag": "svg",
            "attrs": attrs_out,
            "children": child_dicts,
        }
        if self.style:
            out["style"] = dict(self.style)
        return out

    def _bind_reactive_to_scope(
        self,
        root_vdom_id: str,
        scope: Scope,
        emit_op: Callable[[dict[str, Any]], None],
    ) -> dict[str, Any]:
        self._mounted_root_id = root_vdom_id
        self._root_scope = scope
        self._emit_patch_cb = emit_op
        self._register_subtree(self)
        self.defs._register_subtree(self)
        self._bind_node_effects(self, scope)
        if self.defs.children:
            self._bind_node_effects(self.defs, scope)
        tree_payload = {
            "root": self.to_dict(include_xmlns=False, register=False),
            "throttle_ms": self.pointer_throttle_ms,
        }

        def _cleanup() -> None:
            self._mounted_root_id = None
            self._emit_patch_cb = None
            self._root_scope = None

        scope.on_cleanup(_cleanup)
        return tree_payload

    def _invoke(self, fn: Callable[..., Any], ev: SVGEvent) -> None:
        sig = inspect.signature(fn)
        pos = [
            p
            for p in sig.parameters.values()
            if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD, p.VAR_POSITIONAL)
        ]
        res = fn() if not pos else fn(ev)
        if inspect.isawaitable(res):
            import asyncio

            asyncio.ensure_future(res)

    def handle_raw_event(self, payload: dict[str, Any]) -> None:
        ev_name = str(payload.get("name", ""))
        target_id = str(payload.get("target_id", ""))
        chain = [str(cid) for cid in payload.get("chain", [target_id])]
        target_node = self._node_registry.get(target_id)
        ev = SVGEvent(
            name=ev_name,
            target_id=target_id,
            client_x=float(payload.get("client_x", 0.0)),
            client_y=float(payload.get("client_y", 0.0)),
            svg_x=float(payload.get("svg_x", 0.0)),
            svg_y=float(payload.get("svg_y", 0.0)),
            delta_x=float(payload.get("delta_x", 0.0)),
            delta_y=float(payload.get("delta_y", 0.0)),
            button=int(payload.get("button", 0)),
            buttons=int(payload.get("buttons", 0)),
            pointer_id=int(payload.get("pointer_id", 1)),
            pointer_type=str(payload.get("pointer_type", "mouse")),
            handle=payload.get("handle"),
            timestamp=float(payload.get("timestamp", 0.0)),
            key=str(payload.get("key", "")),
            code=str(payload.get("code", "")),
            shift_key=bool(payload.get("shift_key", False)),
            ctrl_key=bool(payload.get("ctrl_key", False)),
            alt_key=bool(payload.get("alt_key", False)),
            meta_key=bool(payload.get("meta_key", False)),
            target=target_node,
            svg=self,
        )
        # Bubble from deepest target up through ancestor groups to root <svg>
        for cid in chain:
            node = self._node_registry.get(cid)
            if node is None:
                continue
            cb = node._events.get(ev_name)
            if cb is not None:
                ev.current_target = node
                self._invoke(cb, ev)
                if ev.propagation_stopped:
                    break

    def to_svg(self) -> str:
        """Serialize this SVG scene graph cleanly into standalone SVG XML."""
        return svg_to_string(self)

    @classmethod
    def from_svg(
        cls, raw_svg: str, *, max_bytes: int = 1_048_576, max_elements: int = 10_000
    ) -> SVG:
        """Safely parse and sanitize untrusted SVG XML into a PyFront `SVG` document."""
        return import_svg(raw_svg, max_bytes=max_bytes, max_elements=max_elements)

    async def export_svg(self, filename: str = "drawing.svg") -> None:
        """Download this SVG scene graph as a clean standalone `.svg` file."""
        xml = self.to_svg()
        _TRANSPORT.notify_binary(
            "files",
            "download_bytes",
            [filename, "image/svg+xml;charset=utf-8"],
            xml.encode("utf-8"),
        )

    async def export_png(self, filename: str = "drawing.png") -> None:
        """Rasterize and download this mounted SVG document as PNG."""
        if not self._mounted_root_id:
            raise RuntimeError("SVG must be mounted before PNG raster export.")
        await _TRANSPORT.call("svg", "download_png", self._mounted_root_id, filename)

    def to_vnode(self) -> VNode:
        props: dict[str, Any] = {"_svg": self}
        if self.test_id is not None:
            props["test_id"] = self.test_id
        if self.class_name_attr():
            props["class_name"] = self.class_name_attr()
        if self.style is not None:
            props["style"] = self.style
        return VNode(type="SVG", props=props, key=self.key)

    def class_name_attr(self) -> str | None:
        c = self.raw_attrs.get("class")
        return str(_resolve(c)) if c is not None else None


__all__ = [
    "Circle",
    "ClipPath",
    "Defs",
    "Desc",
    "Ellipse",
    "Filter",
    "Group",
    "Image",
    "Line",
    "LinearGradient",
    "Mask",
    "Path",
    "Pattern",
    "Polygon",
    "Polyline",
    "RadialGradient",
    "Rect",
    "SVG",
    "SVGClipPath",
    "SVGDefs",
    "SVGElement",
    "SVGEvent",
    "SVGGroup",
    "SVGMask",
    "SVGNode",
    "SVGResource",
    "SVGStop",
    "SVGTransform",
    "Text",
    "TextSpan",
    "Title",
    "import_svg",
    "validate_svg_path_d",
]
