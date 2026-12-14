"""Python-Owned 3D Material System (`Material`, PBR `StandardMaterial`, `PhongMaterial`, etc.).

Material types:
- `StandardMaterial`: Physically based metallic/roughness PBR shading reacting to lights.
- `BasicMaterial`: Unlit flat/textured surface independent of scene illumination.
- `PhongMaterial`: Classic Blinn-Phong diffuse + specular highlight shading for stylized glossy
  looks with lighter shader complexity than PBR `StandardMaterial`.
- `NormalMaterial`: Maps view-space surface normals to RGB colors for geometry debugging.
- `LineBasicMaterial`: Solid/translucent polyline rendering (note: WebGL cores clamp line
  width to `1.0 px` on most desktop ANGLE/OpenGL/Metal drivers regardless of `linewidth`).
- `PointsMaterial`: Point-cloud splats with configurable size and perspective attenuation.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, Literal

from ..reactive import Computed, Effect, State, use_scope
from .textures import Texture

if TYPE_CHECKING:
    from .core import View3D

MaterialSide = Literal["front", "back", "double"]

_MAT_SEQ = 0


def _next_mat_id() -> str:
    global _MAT_SEQ
    _MAT_SEQ += 1
    return f"mat_{_MAT_SEQ}"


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


def _unit_float(v: Any, name: str) -> float:
    f = _finite(v, name)
    if f < 0.0 or f > 1.0:
        raise ValueError(f"{name} must be within [0.0, 1.0], got {v!r}")
    return f


def _nonneg_float(v: Any, name: str) -> float:
    f = _finite(v, name)
    if f < 0.0:
        raise ValueError(f"{name} must be >= 0.0, got {v!r}")
    return f


def _validate_side(side: str, double_sided: bool) -> MaterialSide:
    if double_sided and side == "front":
        return "double"
    if side not in ("front", "back", "double"):
        raise ValueError(f"side must be 'front', 'back', or 'double', got {side!r}")
    return side  # type: ignore[return-value]


def _validate_tex(tex: Texture | None, name: str, expected_linear: bool = False) -> Texture | None:
    if tex is None:
        return None
    if not isinstance(tex, Texture):
        raise TypeError(f"{name} expects a Texture instance or None, got {type(tex).__name__}")
    if expected_linear and tex.color_space == "srgb":
        raise ValueError(
            f"{name} is a linear data texture slot and cannot accept color_space='srgb'; "
            "set color_space='linear'."
        )
    return tex


class Material:
    """Base Python-owned 3D material with ref-counted sharing, cloning, and incremental sync."""

    kind: str = "basic"

    def __init__(
        self,
        *,
        color: Any = "#ffffff",
        opacity: Any = 1.0,
        transparent: Any = False,
        alpha_test: Any = 0.0,
        depth_write: Any = True,
        depth_test: Any = True,
        side: MaterialSide = "front",
        double_sided: bool = False,
        wireframe: Any = False,
        visible: Any = True,
        name: str = "",
        metadata: dict[str, Any] | None = None,
        id: str | None = None,
    ) -> None:
        self.id = id or _next_mat_id()
        self.name = name
        self.metadata: dict[str, Any] = dict(metadata or {})

        self._color = color if _is_reactive(color) else str(color)
        self._opacity = opacity if _is_reactive(opacity) else _unit_float(opacity, "opacity")
        self._transparent = transparent if _is_reactive(transparent) else bool(transparent)
        self._alpha_test = (
            alpha_test if _is_reactive(alpha_test) else _unit_float(alpha_test, "alpha_test")
        )
        self._depth_write = depth_write if _is_reactive(depth_write) else bool(depth_write)
        self._depth_test = depth_test if _is_reactive(depth_test) else bool(depth_test)
        self._side: MaterialSide = _validate_side(side, double_sided)
        self._wireframe = wireframe if _is_reactive(wireframe) else bool(wireframe)
        self._visible = visible if _is_reactive(visible) else bool(visible)

        self._textures: dict[str, Texture | None] = {}
        self._owners: list[View3D] = []
        self._ref_count: int = 0
        self._lifecycle_state: str = "created"
        self._disposed: bool = False

    @property
    def disposed(self) -> bool:
        return self._disposed

    @property
    def lifecycle_state(self) -> str:
        return self._lifecycle_state

    @property
    def ref_count(self) -> int:
        return self._ref_count

    def _retain(self) -> None:
        self._ref_count += 1
        self._disposed = False

    def _release(self) -> bool:
        if self._ref_count > 0:
            self._ref_count -= 1
        return self._ref_count == 0

    def _retain_texture(self, slot: str, tex: Texture | None) -> None:
        old = self._textures.get(slot)
        if old is tex:
            return
        self._textures[slot] = tex
        if tex is not None:
            tex._retain()
            for v in list(self._owners):
                v._register_texture(tex)
        if old is not None and old._release():
            old.dispose()

    def dispose(self, *, force: bool = False) -> bool:
        if self._disposed:
            return False
        if not force and self._ref_count > 0:
            return False
        self._disposed = True
        self._lifecycle_state = "disposed"
        for slot, tex in list(self._textures.items()):
            self._textures[slot] = None
            if tex is not None and tex._release():
                tex.dispose()
        for view in list(self._owners):
            view._emit_op({"op": "dispose_material", "material_id": self.id})
        self._owners.clear()
        return True

    def _emit_prop(self, prop: str, val: Any) -> None:
        for view in list(self._owners):
            view._emit_op({"op": "update_material", "material_id": self.id, "props": {prop: val}})

    def _emit_props(self, props: dict[str, Any]) -> None:
        if not props:
            return
        for view in list(self._owners):
            view._emit_op({"op": "update_material", "material_id": self.id, "props": props})

    @property
    def color(self) -> str:
        return str(_resolve(self._color))

    @color.setter
    def color(self, val: Any) -> None:
        if _is_reactive(val):
            self._color = val
            self._emit_prop("color", str(_resolve(val)))
            return
        s = str(val)
        if not _is_reactive(self._color) and s == self._color:
            return
        self._color = s
        self._emit_prop("color", s)

    @property
    def opacity(self) -> float:
        return _unit_float(_resolve(self._opacity), "opacity")

    @opacity.setter
    def opacity(self, val: float) -> None:
        f = _unit_float(val, "opacity")
        if not _is_reactive(self._opacity) and f == self._opacity:
            return
        self._opacity = f
        self._emit_prop("opacity", f)

    @property
    def transparent(self) -> bool:
        return bool(_resolve(self._transparent))

    @transparent.setter
    def transparent(self, val: bool) -> None:
        b = bool(val)
        if not _is_reactive(self._transparent) and b == self._transparent:
            return
        self._transparent = b
        self._emit_prop("transparent", b)

    @property
    def alpha_test(self) -> float:
        return _unit_float(_resolve(self._alpha_test), "alpha_test")

    @alpha_test.setter
    def alpha_test(self, val: float) -> None:
        f = _unit_float(val, "alpha_test")
        if not _is_reactive(self._alpha_test) and f == self._alpha_test:
            return
        self._alpha_test = f
        self._emit_prop("alpha_test", f)

    @property
    def depth_write(self) -> bool:
        return bool(_resolve(self._depth_write))

    @depth_write.setter
    def depth_write(self, val: bool) -> None:
        b = bool(val)
        if not _is_reactive(self._depth_write) and b == self._depth_write:
            return
        self._depth_write = b
        self._emit_prop("depth_write", b)

    @property
    def depth_test(self) -> bool:
        return bool(_resolve(self._depth_test))

    @depth_test.setter
    def depth_test(self, val: bool) -> None:
        b = bool(val)
        if not _is_reactive(self._depth_test) and b == self._depth_test:
            return
        self._depth_test = b
        self._emit_prop("depth_test", b)

    @property
    def side(self) -> MaterialSide:
        return self._side

    @side.setter
    def side(self, val: MaterialSide) -> None:
        s = _validate_side(val, False)
        if s == self._side:
            return
        self._side = s
        self._emit_prop("side", s)

    @property
    def double_sided(self) -> bool:
        return self._side == "double"

    @double_sided.setter
    def double_sided(self, val: bool) -> None:
        self.side = "double" if val else "front"

    @property
    def wireframe(self) -> bool:
        return bool(_resolve(self._wireframe))

    @wireframe.setter
    def wireframe(self, val: bool) -> None:
        b = bool(val)
        if not _is_reactive(self._wireframe) and b == self._wireframe:
            return
        self._wireframe = b
        self._emit_prop("wireframe", b)

    @property
    def visible(self) -> bool:
        return bool(_resolve(self._visible))

    @visible.setter
    def visible(self, val: bool) -> None:
        b = bool(val)
        if not _is_reactive(self._visible) and b == self._visible:
            return
        self._visible = b
        self._emit_prop("visible", b)

    def _reactive_fields(self) -> dict[str, Any]:
        return {
            "color": self._color,
            "opacity": self._opacity,
            "transparent": self._transparent,
            "alpha_test": self._alpha_test,
            "depth_write": self._depth_write,
            "depth_test": self._depth_test,
            "wireframe": self._wireframe,
            "visible": self._visible,
        }

    def _bind_reactive(self, view: View3D, scope: Any) -> None:
        self._lifecycle_state = "mounted"
        with use_scope(scope):
            for pname, pval in self._reactive_fields().items():
                if _is_reactive(pval):
                    first_m = True

                    def _watch_mat(m: Material = self, k: str = pname, src: Any = pval) -> None:
                        nonlocal first_m
                        resolved = _resolve(src)
                        if first_m:
                            first_m = False
                            return
                        view._emit_op(
                            {"op": "update_material", "material_id": m.id, "props": {k: resolved}}
                        )

                    Effect(_watch_mat)

    def _serialize_textures(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for slot, tex in self._textures.items():
            if tex is not None:
                out[slot] = tex.to_spec()
        return out

    def to_spec(self) -> dict[str, Any]:
        spec: dict[str, Any] = {
            "id": self.id,
            "kind": self.kind,
            "name": self.name,
            "color": self.color,
            "opacity": self.opacity,
            "transparent": self.transparent,
            "alpha_test": self.alpha_test,
            "depth_write": self.depth_write,
            "depth_test": self.depth_test,
            "side": self.side,
            "double_sided": self.double_sided,
            "wireframe": self.wireframe,
            "visible": self.visible,
        }
        tex_specs = self._serialize_textures()
        if tex_specs:
            spec["textures"] = tex_specs
        return spec

    def clone(self) -> Material:
        """Create an independent copy with fresh identity while sharing underlying `Texture`s."""
        return type(self)(
            color=self.color,
            opacity=self.opacity,
            transparent=self.transparent,
            alpha_test=self.alpha_test,
            depth_write=self.depth_write,
            depth_test=self.depth_test,
            side=self.side,
            wireframe=self.wireframe,
            visible=self.visible,
            name=self.name,
            metadata=dict(self.metadata),
        )


Material3D = Material


class BasicMaterial(Material):
    """Unlit 3D material unaffected by scene lighting."""

    kind = "basic"

    def __init__(
        self,
        *,
        color: Any = "#ffffff",
        map: Texture | None = None,
        alpha_map: Texture | None = None,
        opacity: Any = 1.0,
        transparent: Any = False,
        alpha_test: Any = 0.0,
        depth_write: Any = True,
        depth_test: Any = True,
        side: MaterialSide = "front",
        double_sided: bool = False,
        wireframe: Any = False,
        visible: Any = True,
        name: str = "",
        metadata: dict[str, Any] | None = None,
        id: str | None = None,
    ) -> None:
        super().__init__(
            color=color,
            opacity=opacity,
            transparent=transparent,
            alpha_test=alpha_test,
            depth_write=depth_write,
            depth_test=depth_test,
            side=side,
            double_sided=double_sided,
            wireframe=wireframe,
            visible=visible,
            name=name,
            metadata=metadata,
            id=id,
        )
        self._retain_texture("map", _validate_tex(map, "map"))
        self._retain_texture(
            "alpha_map", _validate_tex(alpha_map, "alpha_map", expected_linear=True)
        )

    @property
    def map(self) -> Texture | None:
        return self._textures.get("map")

    @map.setter
    def map(self, tex: Texture | None) -> None:
        v = _validate_tex(tex, "map")
        self._retain_texture("map", v)
        self._emit_prop("map", v.to_spec() if v is not None else None)

    @property
    def alpha_map(self) -> Texture | None:
        return self._textures.get("alpha_map")

    @alpha_map.setter
    def alpha_map(self, tex: Texture | None) -> None:
        v = _validate_tex(tex, "alpha_map", expected_linear=True)
        self._retain_texture("alpha_map", v)
        self._emit_prop("alpha_map", v.to_spec() if v is not None else None)

    def clone(self) -> BasicMaterial:
        return BasicMaterial(
            color=self.color,
            map=self.map,
            alpha_map=self.alpha_map,
            opacity=self.opacity,
            transparent=self.transparent,
            alpha_test=self.alpha_test,
            depth_write=self.depth_write,
            depth_test=self.depth_test,
            side=self.side,
            wireframe=self.wireframe,
            visible=self.visible,
            name=self.name,
            metadata=dict(self.metadata),
        )


class StandardMaterial(Material):
    """Physically based metallic/roughness PBR material."""

    kind = "standard"

    def __init__(
        self,
        *,
        color: Any = "#7c5cfc",
        roughness: Any = 0.55,
        metalness: Any = 0.15,
        emissive: Any = "#000000",
        emissive_intensity: Any = 1.0,
        flat_shading: Any = False,
        map: Texture | None = None,
        normal_map: Texture | None = None,
        roughness_map: Texture | None = None,
        metalness_map: Texture | None = None,
        alpha_map: Texture | None = None,
        emissive_map: Texture | None = None,
        opacity: Any = 1.0,
        transparent: Any = False,
        alpha_test: Any = 0.0,
        depth_write: Any = True,
        depth_test: Any = True,
        side: MaterialSide = "front",
        double_sided: bool = False,
        wireframe: Any = False,
        visible: Any = True,
        name: str = "",
        metadata: dict[str, Any] | None = None,
        id: str | None = None,
    ) -> None:
        super().__init__(
            color=color,
            opacity=opacity,
            transparent=transparent,
            alpha_test=alpha_test,
            depth_write=depth_write,
            depth_test=depth_test,
            side=side,
            double_sided=double_sided,
            wireframe=wireframe,
            visible=visible,
            name=name,
            metadata=metadata,
            id=id,
        )
        self._roughness = (
            roughness if _is_reactive(roughness) else _unit_float(roughness, "roughness")
        )
        self._metalness = (
            metalness if _is_reactive(metalness) else _unit_float(metalness, "metalness")
        )
        self._emissive = emissive if _is_reactive(emissive) else str(emissive)
        self._emissive_intensity = (
            emissive_intensity
            if _is_reactive(emissive_intensity)
            else _nonneg_float(emissive_intensity, "emissive_intensity")
        )
        self._flat_shading = flat_shading if _is_reactive(flat_shading) else bool(flat_shading)
        self._retain_texture("map", _validate_tex(map, "map"))
        self._retain_texture(
            "normal_map", _validate_tex(normal_map, "normal_map", expected_linear=True)
        )
        self._retain_texture(
            "roughness_map", _validate_tex(roughness_map, "roughness_map", expected_linear=True)
        )
        self._retain_texture(
            "metalness_map", _validate_tex(metalness_map, "metalness_map", expected_linear=True)
        )
        self._retain_texture(
            "alpha_map", _validate_tex(alpha_map, "alpha_map", expected_linear=True)
        )
        self._retain_texture("emissive_map", _validate_tex(emissive_map, "emissive_map"))

    @property
    def roughness(self) -> float:
        return _unit_float(_resolve(self._roughness), "roughness")

    @roughness.setter
    def roughness(self, val: float) -> None:
        f = _unit_float(val, "roughness")
        if not _is_reactive(self._roughness) and f == self._roughness:
            return
        self._roughness = f
        self._emit_prop("roughness", f)

    @property
    def metalness(self) -> float:
        return _unit_float(_resolve(self._metalness), "metalness")

    @metalness.setter
    def metalness(self, val: float) -> None:
        f = _unit_float(val, "metalness")
        if not _is_reactive(self._metalness) and f == self._metalness:
            return
        self._metalness = f
        self._emit_prop("metalness", f)

    @property
    def emissive(self) -> str:
        return str(_resolve(self._emissive))

    @emissive.setter
    def emissive(self, val: str) -> None:
        s = str(val)
        if not _is_reactive(self._emissive) and s == self._emissive:
            return
        self._emissive = s
        self._emit_prop("emissive", s)

    @property
    def emissive_intensity(self) -> float:
        return _nonneg_float(_resolve(self._emissive_intensity), "emissive_intensity")

    @emissive_intensity.setter
    def emissive_intensity(self, val: float) -> None:
        f = _nonneg_float(val, "emissive_intensity")
        if not _is_reactive(self._emissive_intensity) and f == self._emissive_intensity:
            return
        self._emissive_intensity = f
        self._emit_prop("emissive_intensity", f)

    @property
    def flat_shading(self) -> bool:
        return bool(_resolve(self._flat_shading))

    @flat_shading.setter
    def flat_shading(self, val: bool) -> None:
        b = bool(val)
        if not _is_reactive(self._flat_shading) and b == self._flat_shading:
            return
        self._flat_shading = b
        self._emit_prop("flat_shading", b)

    @property
    def map(self) -> Texture | None:
        return self._textures.get("map")

    @map.setter
    def map(self, tex: Texture | None) -> None:
        v = _validate_tex(tex, "map")
        self._retain_texture("map", v)
        self._emit_prop("map", v.to_spec() if v is not None else None)

    @property
    def normal_map(self) -> Texture | None:
        return self._textures.get("normal_map")

    @normal_map.setter
    def normal_map(self, tex: Texture | None) -> None:
        v = _validate_tex(tex, "normal_map", expected_linear=True)
        self._retain_texture("normal_map", v)
        self._emit_prop("normal_map", v.to_spec() if v is not None else None)

    @property
    def roughness_map(self) -> Texture | None:
        return self._textures.get("roughness_map")

    @roughness_map.setter
    def roughness_map(self, tex: Texture | None) -> None:
        v = _validate_tex(tex, "roughness_map", expected_linear=True)
        self._retain_texture("roughness_map", v)
        self._emit_prop("roughness_map", v.to_spec() if v is not None else None)

    @property
    def metalness_map(self) -> Texture | None:
        return self._textures.get("metalness_map")

    @metalness_map.setter
    def metalness_map(self, tex: Texture | None) -> None:
        v = _validate_tex(tex, "metalness_map", expected_linear=True)
        self._retain_texture("metalness_map", v)
        self._emit_prop("metalness_map", v.to_spec() if v is not None else None)

    @property
    def alpha_map(self) -> Texture | None:
        return self._textures.get("alpha_map")

    @alpha_map.setter
    def alpha_map(self, tex: Texture | None) -> None:
        v = _validate_tex(tex, "alpha_map", expected_linear=True)
        self._retain_texture("alpha_map", v)
        self._emit_prop("alpha_map", v.to_spec() if v is not None else None)

    @property
    def emissive_map(self) -> Texture | None:
        return self._textures.get("emissive_map")

    @emissive_map.setter
    def emissive_map(self, tex: Texture | None) -> None:
        v = _validate_tex(tex, "emissive_map")
        self._retain_texture("emissive_map", v)
        self._emit_prop("emissive_map", v.to_spec() if v is not None else None)

    def _reactive_fields(self) -> dict[str, Any]:
        fields = super()._reactive_fields()
        fields.update(
            {
                "roughness": self._roughness,
                "metalness": self._metalness,
                "emissive": self._emissive,
                "emissive_intensity": self._emissive_intensity,
                "flat_shading": self._flat_shading,
            }
        )
        return fields

    def to_spec(self) -> dict[str, Any]:
        spec = super().to_spec()
        spec.update(
            {
                "roughness": self.roughness,
                "metalness": self.metalness,
                "emissive": self.emissive,
                "emissive_intensity": self.emissive_intensity,
                "flat_shading": self.flat_shading,
            }
        )
        return spec

    def clone(self) -> StandardMaterial:
        return StandardMaterial(
            color=self.color,
            roughness=self.roughness,
            metalness=self.metalness,
            emissive=self.emissive,
            emissive_intensity=self.emissive_intensity,
            flat_shading=self.flat_shading,
            map=self.map,
            normal_map=self.normal_map,
            roughness_map=self.roughness_map,
            metalness_map=self.metalness_map,
            alpha_map=self.alpha_map,
            emissive_map=self.emissive_map,
            opacity=self.opacity,
            transparent=self.transparent,
            alpha_test=self.alpha_test,
            depth_write=self.depth_write,
            depth_test=self.depth_test,
            side=self.side,
            wireframe=self.wireframe,
            visible=self.visible,
            name=self.name,
            metadata=dict(self.metadata),
        )


class PhongMaterial(Material):
    """Blinn-Phong specular material for non-PBR glossy stylized shading."""

    kind = "phong"

    def __init__(
        self,
        *,
        color: Any = "#ffffff",
        specular: Any = "#444444",
        shininess: Any = 30.0,
        emissive: Any = "#000000",
        emissive_intensity: Any = 1.0,
        flat_shading: Any = False,
        map: Texture | None = None,
        normal_map: Texture | None = None,
        alpha_map: Texture | None = None,
        emissive_map: Texture | None = None,
        opacity: Any = 1.0,
        transparent: Any = False,
        alpha_test: Any = 0.0,
        depth_write: Any = True,
        depth_test: Any = True,
        side: MaterialSide = "front",
        double_sided: bool = False,
        wireframe: Any = False,
        visible: Any = True,
        name: str = "",
        metadata: dict[str, Any] | None = None,
        id: str | None = None,
    ) -> None:
        super().__init__(
            color=color,
            opacity=opacity,
            transparent=transparent,
            alpha_test=alpha_test,
            depth_write=depth_write,
            depth_test=depth_test,
            side=side,
            double_sided=double_sided,
            wireframe=wireframe,
            visible=visible,
            name=name,
            metadata=metadata,
            id=id,
        )
        self._specular = specular if _is_reactive(specular) else str(specular)
        self._shininess = (
            shininess if _is_reactive(shininess) else _nonneg_float(shininess, "shininess")
        )
        self._emissive = emissive if _is_reactive(emissive) else str(emissive)
        self._emissive_intensity = (
            emissive_intensity
            if _is_reactive(emissive_intensity)
            else _nonneg_float(emissive_intensity, "emissive_intensity")
        )
        self._flat_shading = flat_shading if _is_reactive(flat_shading) else bool(flat_shading)
        self._retain_texture("map", _validate_tex(map, "map"))
        self._retain_texture(
            "normal_map", _validate_tex(normal_map, "normal_map", expected_linear=True)
        )
        self._retain_texture(
            "alpha_map", _validate_tex(alpha_map, "alpha_map", expected_linear=True)
        )
        self._retain_texture("emissive_map", _validate_tex(emissive_map, "emissive_map"))

    @property
    def specular(self) -> str:
        return str(_resolve(self._specular))

    @specular.setter
    def specular(self, val: str) -> None:
        s = str(val)
        if not _is_reactive(self._specular) and s == self._specular:
            return
        self._specular = s
        self._emit_prop("specular", s)

    @property
    def shininess(self) -> float:
        return _nonneg_float(_resolve(self._shininess), "shininess")

    @shininess.setter
    def shininess(self, val: float) -> None:
        f = _nonneg_float(val, "shininess")
        if not _is_reactive(self._shininess) and f == self._shininess:
            return
        self._shininess = f
        self._emit_prop("shininess", f)

    @property
    def emissive(self) -> str:
        return str(_resolve(self._emissive))

    @emissive.setter
    def emissive(self, val: str) -> None:
        s = str(val)
        if not _is_reactive(self._emissive) and s == self._emissive:
            return
        self._emissive = s
        self._emit_prop("emissive", s)

    @property
    def emissive_intensity(self) -> float:
        return _nonneg_float(_resolve(self._emissive_intensity), "emissive_intensity")

    @emissive_intensity.setter
    def emissive_intensity(self, val: float) -> None:
        f = _nonneg_float(val, "emissive_intensity")
        if not _is_reactive(self._emissive_intensity) and f == self._emissive_intensity:
            return
        self._emissive_intensity = f
        self._emit_prop("emissive_intensity", f)

    @property
    def flat_shading(self) -> bool:
        return bool(_resolve(self._flat_shading))

    @flat_shading.setter
    def flat_shading(self, val: bool) -> None:
        b = bool(val)
        if not _is_reactive(self._flat_shading) and b == self._flat_shading:
            return
        self._flat_shading = b
        self._emit_prop("flat_shading", b)

    def _reactive_fields(self) -> dict[str, Any]:
        fields = super()._reactive_fields()
        fields.update(
            {
                "specular": self._specular,
                "shininess": self._shininess,
                "emissive": self._emissive,
                "emissive_intensity": self._emissive_intensity,
                "flat_shading": self._flat_shading,
            }
        )
        return fields

    def to_spec(self) -> dict[str, Any]:
        spec = super().to_spec()
        spec.update(
            {
                "specular": self.specular,
                "shininess": self.shininess,
                "emissive": self.emissive,
                "emissive_intensity": self.emissive_intensity,
                "flat_shading": self.flat_shading,
            }
        )
        return spec

    def clone(self) -> PhongMaterial:
        return PhongMaterial(
            color=self.color,
            specular=self.specular,
            shininess=self.shininess,
            emissive=self.emissive,
            emissive_intensity=self.emissive_intensity,
            flat_shading=self.flat_shading,
            map=self._textures.get("map"),
            normal_map=self._textures.get("normal_map"),
            alpha_map=self._textures.get("alpha_map"),
            emissive_map=self._textures.get("emissive_map"),
            opacity=self.opacity,
            transparent=self.transparent,
            alpha_test=self.alpha_test,
            depth_write=self.depth_write,
            depth_test=self.depth_test,
            side=self.side,
            wireframe=self.wireframe,
            visible=self.visible,
            name=self.name,
            metadata=dict(self.metadata),
        )


class NormalMaterial(Material):
    """Diagnostic material mapping geometry normals directly to RGB shading."""

    kind = "normal"

    def __init__(
        self,
        *,
        flat_shading: Any = False,
        opacity: Any = 1.0,
        transparent: Any = False,
        depth_write: Any = True,
        depth_test: Any = True,
        side: MaterialSide = "front",
        double_sided: bool = False,
        wireframe: Any = False,
        visible: Any = True,
        name: str = "",
        metadata: dict[str, Any] | None = None,
        id: str | None = None,
    ) -> None:
        super().__init__(
            color="#ffffff",
            opacity=opacity,
            transparent=transparent,
            depth_write=depth_write,
            depth_test=depth_test,
            side=side,
            double_sided=double_sided,
            wireframe=wireframe,
            visible=visible,
            name=name,
            metadata=metadata,
            id=id,
        )
        self._flat_shading = flat_shading if _is_reactive(flat_shading) else bool(flat_shading)

    @property
    def flat_shading(self) -> bool:
        return bool(_resolve(self._flat_shading))

    @flat_shading.setter
    def flat_shading(self, val: bool) -> None:
        b = bool(val)
        if not _is_reactive(self._flat_shading) and b == self._flat_shading:
            return
        self._flat_shading = b
        self._emit_prop("flat_shading", b)

    def _reactive_fields(self) -> dict[str, Any]:
        fields = super()._reactive_fields()
        fields["flat_shading"] = self._flat_shading
        return fields

    def to_spec(self) -> dict[str, Any]:
        spec = super().to_spec()
        spec["flat_shading"] = self.flat_shading
        return spec

    def clone(self) -> NormalMaterial:
        return NormalMaterial(
            flat_shading=self.flat_shading,
            opacity=self.opacity,
            transparent=self.transparent,
            depth_write=self.depth_write,
            depth_test=self.depth_test,
            side=self.side,
            wireframe=self.wireframe,
            visible=self.visible,
            name=self.name,
            metadata=dict(self.metadata),
        )


class LineBasicMaterial(Material):
    """Material for `Line` geometry. Note: WebGL cores clamp `linewidth` to 1.0 on most GPUs."""

    kind = "line_basic"

    def __init__(
        self,
        *,
        color: Any = "#ffffff",
        linewidth: Any = 1.0,
        opacity: Any = 1.0,
        transparent: Any = False,
        depth_write: Any = True,
        depth_test: Any = True,
        visible: Any = True,
        name: str = "",
        metadata: dict[str, Any] | None = None,
        id: str | None = None,
    ) -> None:
        super().__init__(
            color=color,
            opacity=opacity,
            transparent=transparent,
            depth_write=depth_write,
            depth_test=depth_test,
            visible=visible,
            name=name,
            metadata=metadata,
            id=id,
        )
        self._linewidth = max(0.5, _finite(_resolve(linewidth), "linewidth"))

    @property
    def linewidth(self) -> float:
        return self._linewidth

    def to_spec(self) -> dict[str, Any]:
        spec = super().to_spec()
        spec["linewidth"] = self._linewidth
        return spec


class PointsMaterial(Material):
    """Material for 3D `Points` point clouds."""

    kind = "points"

    def __init__(
        self,
        *,
        color: Any = "#ffffff",
        size: Any = 0.08,
        size_attenuation: bool = True,
        opacity: Any = 1.0,
        transparent: Any = False,
        alpha_test: Any = 0.0,
        depth_write: Any = True,
        depth_test: Any = True,
        visible: Any = True,
        name: str = "",
        metadata: dict[str, Any] | None = None,
        id: str | None = None,
    ) -> None:
        super().__init__(
            color=color,
            opacity=opacity,
            transparent=transparent,
            alpha_test=alpha_test,
            depth_write=depth_write,
            depth_test=depth_test,
            visible=visible,
            name=name,
            metadata=metadata,
            id=id,
        )
        self._size = size if _is_reactive(size) else max(0.001, _finite(size, "size"))
        self.size_attenuation = bool(size_attenuation)

    @property
    def size(self) -> float:
        return max(0.001, _finite(_resolve(self._size), "size"))

    @size.setter
    def size(self, val: float) -> None:
        f = max(0.001, _finite(val, "size"))
        if not _is_reactive(self._size) and f == self._size:
            return
        self._size = f
        self._emit_prop("size", f)

    def _reactive_fields(self) -> dict[str, Any]:
        fields = super()._reactive_fields()
        fields["size"] = self._size
        return fields

    def to_spec(self) -> dict[str, Any]:
        spec = super().to_spec()
        spec["size"] = self.size
        spec["size_attenuation"] = self.size_attenuation
        return spec

    def clone(self) -> PointsMaterial:
        return PointsMaterial(
            color=self.color,
            size=self.size,
            size_attenuation=self.size_attenuation,
            opacity=self.opacity,
            transparent=self.transparent,
            alpha_test=self.alpha_test,
            depth_write=self.depth_write,
            depth_test=self.depth_test,
            visible=self.visible,
            name=self.name,
            metadata=dict(self.metadata),
        )


def _bind_material_type_check_helper(_fn: Callable[..., Any]) -> None:
    return None
