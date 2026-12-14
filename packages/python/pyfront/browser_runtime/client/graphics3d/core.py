"""Phase H4.1–H4.6 Python-Owned 3D Scene Graph, Materials, Lights, Cameras, Controls,
Raycasting, Asset Loading, Instancing & Browser-Driven Animation.
"""

from __future__ import annotations

import math
import struct
from collections.abc import Callable, Sequence
from typing import Any

from ..browser import _TRANSPORT
from ..components import VNode
from ..reactive import Computed, Effect, Scope, State, use_scope
from .animation3d import Animation3D
from .cameras import Camera3D, OrthographicCamera, PerspectiveCamera
from .controls import OrbitControls, TransformControls
from .environment import (
    Fog,
    FogExp2,
    OutputColorSpace,
    RendererConfig,
    ShadowMapType,
    ToneMappingMode,
)
from .events import PointerEvent3D, RayHit
from .geometry import (
    BoxGeometry,
    BufferGeometry,
    CapsuleGeometry,
    ConeGeometry,
    CylinderGeometry,
    PlaneGeometry,
    SphereGeometry,
    TorusGeometry,
)
from .materials import (
    BasicMaterial,
    LineBasicMaterial,
    Material,
    Material3D,
    NormalMaterial,
    PhongMaterial,
    PointsMaterial,
    StandardMaterial,
)
from .math3d import Euler, Matrix4, Quaternion, Vector3, _finite
from .textures import DataTexture, Texture

THREE_ENGINE_VERSION = "0.187.0"

_OBJ3D_SEQ = 0


def _next_3d_id(prefix: str) -> str:
    global _OBJ3D_SEQ
    _OBJ3D_SEQ += 1
    return f"{prefix}_{_OBJ3D_SEQ}"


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


def _quat_tuple(val: Quaternion | Sequence[float | int]) -> tuple[float, float, float, float]:
    return Quaternion.coerce(val).to_tuple()


class Object3D:
    """Base Python-owned 3D scene graph node with hierarchical local/world transforms.

    Angle units:
    - `rotation` uses **radians** `(rx, ry, rz)` (`XYZ` Euler order by default).
    - `rotation_degrees` uses **degrees** `(dx, dy, dz)` as an explicit convenience property.
    """

    kind: str = "object3d"

    def __init__(
        self,
        *children: Object3D,
        position: Any = (0.0, 0.0, 0.0),
        rotation: Any = (0.0, 0.0, 0.0),
        quaternion: Any = None,
        scale: Any = (1.0, 1.0, 1.0),
        visible: Any = True,
        cast_shadow: Any = False,
        receive_shadow: Any = False,
        pickable: bool = True,
        render_order: int = 0,
        name: str = "",
        metadata: dict[str, Any] | None = None,
        id: str | None = None,
        on_click: Callable[[PointerEvent3D], Any] | None = None,
        on_dblclick: Callable[[PointerEvent3D], Any] | None = None,
        on_pointer_down: Callable[[PointerEvent3D], Any] | None = None,
        on_pointer_up: Callable[[PointerEvent3D], Any] | None = None,
        on_pointer_enter: Callable[[PointerEvent3D], Any] | None = None,
        on_pointer_leave: Callable[[PointerEvent3D], Any] | None = None,
        on_pointer_move: Callable[[PointerEvent3D], Any] | None = None,
    ) -> None:
        self.id = id or _next_3d_id(self.kind)
        self.name = name
        self.parent: Object3D | Scene | None = None
        self.children: list[Object3D] = []
        self._position = position if _is_reactive(position) else _vec3_tuple(position, "position")
        if quaternion is not None:
            self._quaternion: Any = (
                quaternion if _is_reactive(quaternion) else _quat_tuple(quaternion)
            )
            self._rotation: Any = (
                Euler(0.0, 0.0, 0.0).to_tuple()
                if _is_reactive(quaternion)
                else Quaternion.coerce(self._quaternion).to_euler().to_tuple()
            )
            self._prefer_quat = True
        else:
            self._rotation = (
                rotation
                if _is_reactive(rotation)
                else Euler.coerce(rotation, "rotation").to_tuple()
            )
            self._quaternion = (
                Quaternion.identity().to_tuple()
                if _is_reactive(rotation)
                else Quaternion.from_euler(self._rotation).to_tuple()
            )
            self._prefer_quat = False
        self._scale = scale if _is_reactive(scale) else _vec3_tuple(scale, "scale")
        self._visible = visible if _is_reactive(visible) else bool(visible)
        self._cast_shadow = cast_shadow if _is_reactive(cast_shadow) else bool(cast_shadow)
        self._receive_shadow = (
            receive_shadow if _is_reactive(receive_shadow) else bool(receive_shadow)
        )
        self.pickable = bool(pickable)
        self.render_order = int(render_order)
        self.metadata: dict[str, Any] = dict(metadata or {})
        self.on_click = on_click
        self.on_dblclick = on_dblclick
        self.on_pointer_down = on_pointer_down
        self.on_pointer_up = on_pointer_up
        self.on_pointer_enter = on_pointer_enter
        self.on_pointer_leave = on_pointer_leave
        self.on_pointer_move = on_pointer_move
        self._scene_owner: Scene | None = None
        self._lifecycle_state: str = "created"
        self._disposed: bool = False
        for ch in children:
            self.add(ch)

    @property
    def disposed(self) -> bool:
        return self._disposed

    @property
    def lifecycle_state(self) -> str:
        return self._lifecycle_state

    def _emit_to_views(self, op: dict[str, Any]) -> None:
        if self._scene_owner is not None:
            self._scene_owner._emit_op(op)

    def _attach_scene(self, scene: Scene | None) -> None:
        self._scene_owner = scene
        if scene is not None and not self._disposed:
            self._lifecycle_state = "mounted" if scene._owners else "attached"
        elif self._disposed:
            self._lifecycle_state = "disposed"
        else:
            self._lifecycle_state = "created"
        for ch in self.children:
            ch._attach_scene(scene)

    @property
    def position(self) -> tuple[float, float, float]:
        return _vec3_tuple(_resolve(self._position), "position")

    @position.setter
    def position(self, val: Vector3 | Sequence[float | int]) -> None:
        vec = _vec3_tuple(val, "position")
        if not _is_reactive(self._position) and vec == self._position:
            return
        self._position = vec
        self._emit_to_views({"op": "update_object", "object_id": self.id, "position": list(vec)})

    @property
    def rotation(self) -> tuple[float, float, float]:
        if self._prefer_quat:
            return Quaternion.coerce(_resolve(self._quaternion)).to_euler().to_tuple()
        return Euler.coerce(_resolve(self._rotation), "rotation").to_tuple()

    @rotation.setter
    def rotation(self, val: Euler | Sequence[float | int]) -> None:
        vec = Euler.coerce(val, "rotation").to_tuple()
        if not _is_reactive(self._rotation) and not self._prefer_quat and vec == self._rotation:
            return
        self._prefer_quat = False
        self._rotation = vec
        self._quaternion = Quaternion.from_euler(vec).to_tuple()
        self._emit_to_views({"op": "update_object", "object_id": self.id, "rotation": list(vec)})

    @property
    def rotation_degrees(self) -> tuple[float, float, float]:
        rx, ry, rz = self.rotation
        return (math.degrees(rx), math.degrees(ry), math.degrees(rz))

    @rotation_degrees.setter
    def rotation_degrees(self, val: Sequence[float | int]) -> None:
        items = tuple(val)
        if len(items) != 3:
            raise ValueError(f"rotation_degrees expects 3 angles, got {len(items)}")
        e = Euler.from_degrees(float(items[0]), float(items[1]), float(items[2]))
        self.rotation = e.to_tuple()

    @property
    def quaternion(self) -> tuple[float, float, float, float]:
        if self._prefer_quat:
            return _quat_tuple(_resolve(self._quaternion))
        return Quaternion.from_euler(_resolve(self._rotation)).to_tuple()

    @quaternion.setter
    def quaternion(self, val: Quaternion | Sequence[float | int]) -> None:
        q = Quaternion.coerce(val).normalize()
        qt = q.to_tuple()
        if not _is_reactive(self._quaternion) and self._prefer_quat and qt == self._quaternion:
            return
        self._prefer_quat = True
        self._quaternion = qt
        self._rotation = q.to_euler().to_tuple()
        self._emit_to_views({"op": "update_object", "object_id": self.id, "quaternion": list(qt)})

    @property
    def scale(self) -> tuple[float, float, float]:
        return _vec3_tuple(_resolve(self._scale), "scale")

    @scale.setter
    def scale(self, val: Vector3 | Sequence[float | int]) -> None:
        vec = _vec3_tuple(val, "scale")
        if not _is_reactive(self._scale) and vec == self._scale:
            return
        self._scale = vec
        self._emit_to_views({"op": "update_object", "object_id": self.id, "scale": list(vec)})

    @property
    def visible(self) -> bool:
        return bool(_resolve(self._visible))

    @visible.setter
    def visible(self, val: bool) -> None:
        b = bool(val)
        if not _is_reactive(self._visible) and b == self._visible:
            return
        self._visible = b
        self._emit_to_views({"op": "update_object", "object_id": self.id, "visible": b})

    @property
    def cast_shadow(self) -> bool:
        return bool(_resolve(self._cast_shadow))

    @cast_shadow.setter
    def cast_shadow(self, val: bool) -> None:
        b = bool(val)
        if not _is_reactive(self._cast_shadow) and b == self._cast_shadow:
            return
        self._cast_shadow = b
        self._emit_to_views({"op": "update_object", "object_id": self.id, "cast_shadow": b})

    @property
    def receive_shadow(self) -> bool:
        return bool(_resolve(self._receive_shadow))

    @receive_shadow.setter
    def receive_shadow(self, val: bool) -> None:
        b = bool(val)
        if not _is_reactive(self._receive_shadow) and b == self._receive_shadow:
            return
        self._receive_shadow = b
        self._emit_to_views({"op": "update_object", "object_id": self.id, "receive_shadow": b})

    def local_matrix(self) -> Matrix4:
        return Matrix4.compose(self.position, self.quaternion, self.scale)

    def world_matrix(self) -> Matrix4:
        local = self.local_matrix()
        if isinstance(self.parent, Object3D):
            return self.parent.world_matrix() @ local
        return local

    def world_position(self) -> Vector3:
        pos, _, _ = self.world_matrix().decompose()
        return pos

    def world_quaternion(self) -> Quaternion:
        _, q, _ = self.world_matrix().decompose()
        return q

    def world_scale(self) -> Vector3:
        _, _, s = self.world_matrix().decompose()
        return s

    def local_to_world(self, point: Vector3 | Sequence[float | int]) -> Vector3:
        return self.world_matrix().transform_point(point)

    def world_to_local(self, point: Vector3 | Sequence[float | int]) -> Vector3:
        return self.world_matrix().inverse().transform_point(point)

    def _check_no_cycle(self, candidate_child: Object3D) -> None:
        cur: Any = self
        while cur is not None:
            if cur is candidate_child:
                raise ValueError(
                    f"Circular parent-child relationship detected for {candidate_child.id!r}."
                )
            cur = getattr(cur, "parent", None)

    def add(self, *objects: Object3D) -> Object3D:
        for obj in objects:
            self.insert(len(self.children), obj)
        return self

    def insert(self, index: int, obj: Object3D) -> Object3D:
        if self._disposed:
            raise RuntimeError(f"Cannot attach child to disposed object {self.id!r}.")
        self._check_no_cycle(obj)
        prev_parent = obj.parent
        prev_scene = obj._scene_owner

        if prev_parent is self:
            if obj in self.children:
                self.children.remove(obj)
            idx = max(0, min(index, len(self.children)))
            self.children.insert(idx, obj)
            if self._scene_owner is not None:
                self._scene_owner._emit_op(
                    {
                        "op": "reparent_object",
                        "object_id": obj.id,
                        "parent_id": self.id,
                        "index": idx,
                    }
                )
            return self

        same_mounted_scene = (
            prev_scene is not None
            and self._scene_owner is prev_scene
            and bool(prev_scene._owners)
        )
        if prev_parent is not None and isinstance(prev_parent, (Object3D, Scene)):
            prev_parent._detach_child_only(obj) if same_mounted_scene else prev_parent.remove(obj)

        obj.parent = self
        idx = max(0, min(index, len(self.children)))
        self.children.insert(idx, obj)
        obj._attach_scene(self._scene_owner)

        if same_mounted_scene and self._scene_owner is not None:
            self._scene_owner._emit_op(
                {
                    "op": "reparent_object",
                    "object_id": obj.id,
                    "parent_id": self.id,
                    "index": idx,
                }
            )
        elif self._scene_owner is not None:
            self._scene_owner._register_and_emit_add(parent_id=self.id, obj=obj, index=idx)
        return self

    def _detach_child_only(self, obj: Object3D) -> bool:
        if obj in self.children:
            self.children.remove(obj)
            obj.parent = None
            return True
        return False

    def remove(self, obj_or_id: Object3D | str) -> bool:
        tid = obj_or_id.id if isinstance(obj_or_id, Object3D) else str(obj_or_id)
        for idx, ch in enumerate(self.children):
            if ch.id == tid:
                self.children.pop(idx)
                ch.parent = None
                scene_owner = self._scene_owner
                ch._attach_scene(None)
                if scene_owner is not None:
                    scene_owner._emit_op({"op": "remove_object", "object_id": tid})
                return True
        return False

    def traverse(self, fn: Callable[[Object3D], Any]) -> None:
        fn(self)
        for ch in list(self.children):
            ch.traverse(fn)

    def _release_resources(self) -> None:
        return None

    def dispose(self) -> None:
        if self._disposed:
            return
        self._disposed = True
        self._lifecycle_state = "disposed"
        for ch in list(self.children):
            ch.dispose()
        if isinstance(self.parent, (Object3D, Scene)):
            self.parent.remove(self)
        self.children.clear()
        self._release_resources()

    def _has_pointer_handlers(self) -> bool:
        return any(
            cb is not None
            for cb in (
                self.on_click,
                self.on_dblclick,
                self.on_pointer_down,
                self.on_pointer_up,
                self.on_pointer_enter,
                self.on_pointer_leave,
                self.on_pointer_move,
            )
        )

    def _sync_transform_from_browser(
        self,
        *,
        position: Sequence[float] | None = None,
        rotation: Sequence[float] | None = None,
        scale: Sequence[float] | None = None,
    ) -> None:
        if position is not None and not _is_reactive(self._position):
            self._position = (float(position[0]), float(position[1]), float(position[2]))
        if rotation is not None and not _is_reactive(self._rotation):
            r = (float(rotation[0]), float(rotation[1]), float(rotation[2]))
            self._prefer_quat = False
            self._rotation = r
            self._quaternion = Quaternion.from_euler(r).to_tuple()
        if scale is not None and not _is_reactive(self._scale):
            self._scale = (float(scale[0]), float(scale[1]), float(scale[2]))

    def to_spec(self) -> dict[str, Any]:
        spec: dict[str, Any] = {
            "id": self.id,
            "kind": self.kind,
            "name": self.name,
            "position": list(self.position),
            "scale": list(self.scale),
            "visible": self.visible,
            "cast_shadow": self.cast_shadow,
            "receive_shadow": self.receive_shadow,
            "pickable": self.pickable,
            "interactive": self._has_pointer_handlers(),
            "render_order": self.render_order,
            "children": [ch.to_spec() for ch in self.children],
        }
        if self._prefer_quat:
            spec["quaternion"] = list(self.quaternion)
        else:
            spec["rotation"] = list(self.rotation)
        return spec


class Group(Object3D):
    """Transform container grouping child 3D objects."""

    kind = "group"


class _RenderableObject3D(Object3D):
    """Shared base for `Mesh`, `Line`, and `Points` holding retained geometry + material refs."""

    def __init__(
        self,
        geometry: BufferGeometry,
        material: Material3D,
        *,
        position: Any = (0.0, 0.0, 0.0),
        rotation: Any = (0.0, 0.0, 0.0),
        quaternion: Any = None,
        scale: Any = (1.0, 1.0, 1.0),
        visible: Any = True,
        cast_shadow: Any = False,
        receive_shadow: Any = False,
        pickable: bool = True,
        render_order: int = 0,
        name: str = "",
        metadata: dict[str, Any] | None = None,
        id: str | None = None,
        on_click: Callable[[PointerEvent3D], Any] | None = None,
        on_dblclick: Callable[[PointerEvent3D], Any] | None = None,
        on_pointer_down: Callable[[PointerEvent3D], Any] | None = None,
        on_pointer_up: Callable[[PointerEvent3D], Any] | None = None,
        on_pointer_enter: Callable[[PointerEvent3D], Any] | None = None,
        on_pointer_leave: Callable[[PointerEvent3D], Any] | None = None,
        on_pointer_move: Callable[[PointerEvent3D], Any] | None = None,
    ) -> None:
        super().__init__(
            position=position,
            rotation=rotation,
            quaternion=quaternion,
            scale=scale,
            visible=visible,
            cast_shadow=cast_shadow,
            receive_shadow=receive_shadow,
            pickable=pickable,
            render_order=render_order,
            name=name,
            metadata=metadata,
            id=id,
            on_click=on_click,
            on_dblclick=on_dblclick,
            on_pointer_down=on_pointer_down,
            on_pointer_up=on_pointer_up,
            on_pointer_enter=on_pointer_enter,
            on_pointer_leave=on_pointer_leave,
            on_pointer_move=on_pointer_move,
        )
        self._geometry = geometry
        self._material = material
        self._geometry._retain()
        self._material._retain()

    @property
    def geometry(self) -> BufferGeometry:
        return self._geometry

    @geometry.setter
    def geometry(self, new_geom: BufferGeometry) -> None:
        if new_geom is self._geometry:
            return
        old = self._geometry
        self._geometry = new_geom
        new_geom._retain()
        if self._scene_owner is not None:
            for view in list(self._scene_owner._owners):
                view._register_geometry(new_geom)
            self._scene_owner._emit_op(
                {
                    "op": "replace_geometry",
                    "object_id": self.id,
                    "geometry": new_geom.to_spec(),
                }
            )
        if old._release():
            old.dispose()

    @property
    def material(self) -> Material3D:
        return self._material

    @material.setter
    def material(self, new_mat: Material3D) -> None:
        if new_mat is self._material:
            return
        old = self._material
        self._material = new_mat
        new_mat._retain()
        if self._scene_owner is not None:
            for view in list(self._scene_owner._owners):
                view._register_material(new_mat)
            self._scene_owner._emit_op(
                {
                    "op": "replace_material",
                    "object_id": self.id,
                    "material": new_mat.to_spec(),
                }
            )
        if old._release():
            old.dispose()

    def _release_resources(self) -> None:
        if self._geometry._release():
            self._geometry.dispose()
        if self._material._release():
            self._material.dispose()

    def to_spec(self) -> dict[str, Any]:
        spec = super().to_spec()
        spec["geometry"] = self._geometry.to_spec()
        spec["material"] = self._material.to_spec()
        return spec


class Mesh(_RenderableObject3D):
    """Renderable 3D surface mesh pairing a geometry and surface material."""

    kind = "mesh"


def _parse_rgb_color(val: str | Sequence[float | int]) -> tuple[float, float, float]:
    if isinstance(val, str):
        s = val.strip().lstrip("#")
        if len(s) == 3:
            s = "".join(ch * 2 for ch in s)
        if len(s) == 6:
            return (
                int(s[0:2], 16) / 255.0,
                int(s[2:4], 16) / 255.0,
                int(s[4:6], 16) / 255.0,
            )
        raise ValueError(f"Invalid hex color string {val!r}")
    items = tuple(val)
    if len(items) != 3:
        raise ValueError(f"Expected (r, g, b) tuple, got {val!r}")
    return (
        max(0.0, min(1.0, _finite(items[0], "r"))),
        max(0.0, min(1.0, _finite(items[1], "g"))),
        max(0.0, min(1.0, _finite(items[2], "b"))),
    )


class InstancedMesh(_RenderableObject3D):
    """High-scale single-draw-call instanced mesh driven by packed `Float32Array` buffers."""

    kind = "instanced_mesh"

    def __init__(
        self,
        geometry: BufferGeometry,
        material: Material3D,
        count: int,
        *,
        frustum_culled: bool = True,
        position: Any = (0.0, 0.0, 0.0),
        rotation: Any = (0.0, 0.0, 0.0),
        quaternion: Any = None,
        scale: Any = (1.0, 1.0, 1.0),
        visible: Any = True,
        cast_shadow: Any = False,
        receive_shadow: Any = False,
        pickable: bool = True,
        render_order: int = 0,
        name: str = "",
        metadata: dict[str, Any] | None = None,
        id: str | None = None,
        on_click: Callable[[PointerEvent3D], Any] | None = None,
    ) -> None:
        super().__init__(
            geometry=geometry,
            material=material,
            position=position,
            rotation=rotation,
            quaternion=quaternion,
            scale=scale,
            visible=visible,
            cast_shadow=cast_shadow,
            receive_shadow=receive_shadow,
            pickable=pickable,
            render_order=render_order,
            name=name,
            metadata=metadata,
            id=id,
            on_click=on_click,
        )
        n = int(count)
        if n < 1:
            raise ValueError(f"InstancedMesh count must be >= 1, got {count!r}")
        self.count = n
        self.frustum_culled = bool(frustum_culled)
        ident = struct.pack(
            "<16f",
            1.0, 0.0, 0.0, 0.0,
            0.0, 1.0, 0.0, 0.0,
            0.0, 0.0, 1.0, 0.0,
            0.0, 0.0, 0.0, 1.0,
        )
        self._matrices = bytearray(ident * n)
        self._colors: bytearray | None = None

    def _check_idx(self, index: int) -> int:
        i = int(index)
        if i < 0 or i >= self.count:
            raise IndexError(f"Instance index {i} out of bounds [0, {self.count})")
        return i

    def set_matrix_at(self, index: int, matrix: Matrix4 | Sequence[float]) -> None:
        i = self._check_idx(index)
        elems = matrix.elements if isinstance(matrix, Matrix4) else tuple(float(v) for v in matrix)
        if len(elems) != 16:
            raise ValueError(f"Expected 16 matrix elements, got {len(elems)}")
        off = i * 64
        struct.pack_into("<16f", self._matrices, off, *elems)

    def set_transform_at(
        self,
        index: int,
        *,
        position: Vector3 | Sequence[float | int] = (0.0, 0.0, 0.0),
        rotation: Euler | Sequence[float | int] = (0.0, 0.0, 0.0),
        scale: Vector3 | Sequence[float | int] = (1.0, 1.0, 1.0),
    ) -> None:
        q = Quaternion.from_euler(rotation)
        mat = Matrix4.compose(position, q, scale)
        self.set_matrix_at(index, mat)

    def set_color_at(self, index: int, color: str | Sequence[float | int]) -> None:
        i = self._check_idx(index)
        if self._colors is None:
            white = struct.pack("<3f", 1.0, 1.0, 1.0)
            self._colors = bytearray(white * self.count)
        r, g, b = _parse_rgb_color(color)
        struct.pack_into("<3f", self._colors, i * 12, r, g, b)

    def set_matrices_bytes(self, raw: bytes | bytearray | memoryview) -> None:
        buf = bytes(raw)
        expected = self.count * 64
        if len(buf) != expected:
            raise ValueError(
                f"InstancedMesh matrices byte length {len(buf)} != expected {expected} bytes"
            )
        self._matrices = bytearray(buf)

    def set_colors_bytes(self, raw: bytes | bytearray | memoryview) -> None:
        buf = bytes(raw)
        expected = self.count * 12
        if len(buf) != expected:
            raise ValueError(
                f"InstancedMesh colors byte length {len(buf)} != expected {expected} bytes"
            )
        self._colors = bytearray(buf)

    def _pack_binary(self) -> tuple[dict[str, Any], bytes]:
        has_colors = self._colors is not None
        header = {"count": self.count, "has_colors": has_colors}
        payload = bytes(self._matrices) + (bytes(self._colors) if self._colors is not None else b"")
        return header, payload

    def commit(self) -> None:
        """Upload instance matrix (and optional color) buffers to mounted `View3D`s."""
        if self._scene_owner is None:
            return
        header, payload = self._pack_binary()
        for view in list(self._scene_owner._owners):
            vid = view._mounted_id or view.id
            view._binary_uploads_sent += 1
            _TRANSPORT.notify_binary("view3d", "upload_instances", [vid, self.id, header], payload)

    def _bind_extra_reactive(self, view: View3D, scope: Any) -> None:
        header, payload = self._pack_binary()
        vid = view._mounted_id or view.id
        view._binary_uploads_sent += 1
        _TRANSPORT.notify_binary("view3d", "upload_instances", [vid, self.id, header], payload)

    def to_spec(self) -> dict[str, Any]:
        spec = super().to_spec()
        spec["count"] = self.count
        spec["frustum_culled"] = self.frustum_culled
        spec["has_colors"] = self._colors is not None
        return spec


class Line(_RenderableObject3D):
    """Renderable 3D polyline / wireframe primitive."""

    kind = "line"

    def __init__(
        self,
        geometry: BufferGeometry,
        material: Material3D | None = None,
        *,
        position: Any = (0.0, 0.0, 0.0),
        rotation: Any = (0.0, 0.0, 0.0),
        quaternion: Any = None,
        scale: Any = (1.0, 1.0, 1.0),
        visible: Any = True,
        cast_shadow: Any = False,
        receive_shadow: Any = False,
        render_order: int = 0,
        name: str = "",
        metadata: dict[str, Any] | None = None,
        id: str | None = None,
    ) -> None:
        super().__init__(
            geometry=geometry,
            material=material or LineBasicMaterial(),
            position=position,
            rotation=rotation,
            quaternion=quaternion,
            scale=scale,
            visible=visible,
            cast_shadow=cast_shadow,
            receive_shadow=receive_shadow,
            render_order=render_order,
            name=name,
            metadata=metadata,
            id=id,
        )


class Points(_RenderableObject3D):
    """Renderable 3D point cloud primitive."""

    kind = "points"

    def __init__(
        self,
        geometry: BufferGeometry,
        material: Material3D | None = None,
        *,
        position: Any = (0.0, 0.0, 0.0),
        rotation: Any = (0.0, 0.0, 0.0),
        quaternion: Any = None,
        scale: Any = (1.0, 1.0, 1.0),
        visible: Any = True,
        cast_shadow: Any = False,
        receive_shadow: Any = False,
        render_order: int = 0,
        name: str = "",
        metadata: dict[str, Any] | None = None,
        id: str | None = None,
    ) -> None:
        super().__init__(
            geometry=geometry,
            material=material or PointsMaterial(),
            position=position,
            rotation=rotation,
            quaternion=quaternion,
            scale=scale,
            visible=visible,
            cast_shadow=cast_shadow,
            receive_shadow=receive_shadow,
            render_order=render_order,
            name=name,
            metadata=metadata,
            id=id,
        )


class AxesHelper(Object3D):
    """RGB XYZ coordinate axis helper."""

    kind = "axes_helper"

    def __init__(self, size: float = 1.0, *, name: str = "", id: str | None = None) -> None:
        super().__init__(pickable=False, name=name, id=id)
        self.size = _finite(size, "size")
        if self.size <= 0.0:
            raise ValueError("AxesHelper size must be positive.")

    def to_spec(self) -> dict[str, Any]:
        spec = super().to_spec()
        spec["size"] = self.size
        return spec


class GridHelper(Object3D):
    """XZ reference ground grid helper."""

    kind = "grid_helper"

    def __init__(
        self,
        size: float = 10.0,
        divisions: int = 10,
        *,
        color_center: str = "#64748b",
        color_grid: str = "#334155",
        name: str = "",
        id: str | None = None,
    ) -> None:
        super().__init__(pickable=False, name=name, id=id)
        self.size = _finite(size, "size")
        if self.size <= 0.0:
            raise ValueError("GridHelper size must be positive.")
        self.divisions = max(1, int(divisions))
        self.color_center = color_center
        self.color_grid = color_grid

    def to_spec(self) -> dict[str, Any]:
        spec = super().to_spec()
        spec["size"] = self.size
        spec["divisions"] = self.divisions
        spec["color_center"] = self.color_center
        spec["color_grid"] = self.color_grid
        return spec


class Scene:
    """Root 3D scene graph container with background, fog, and environment configuration."""

    def __init__(
        self,
        *children: Object3D,
        background: Any = "#0f172a",
        fog: Any = None,
        environment: Texture | None = None,
        id: str | None = None,
    ) -> None:
        self.id = id or _next_3d_id("scene3d")
        self._background = background
        self._fog: Any = None
        self._environment: Texture | None = None
        self.children: list[Object3D] = []
        self._owners: list[View3D] = []
        self._disposed: bool = False
        if fog is not None:
            self._attach_fog_ref(fog)
        if environment is not None:
            if not isinstance(environment, Texture):
                raise TypeError(
                    "environment expects a Texture instance or None, "
                    f"got {type(environment).__name__}"
                )
            self._environment = environment
            environment._retain()
        for ch in children:
            self.add(ch)

    def _attach_fog_ref(self, fog_or_reactive: Any) -> None:
        self._fog = fog_or_reactive
        if isinstance(fog_or_reactive, (Fog, FogExp2)) and self not in fog_or_reactive._scenes:
            fog_or_reactive._scenes.append(self)

    def _detach_fog_ref(self, old_fog: Any) -> None:
        if isinstance(old_fog, (Fog, FogExp2)) and self in old_fog._scenes:
            old_fog._scenes.remove(self)

    @property
    def disposed(self) -> bool:
        return self._disposed

    def _emit_op(self, op: dict[str, Any]) -> None:
        for view in list(self._owners):
            view._emit_op(op)

    def _register_and_emit_add(
        self, *, parent_id: str | None, obj: Object3D, index: int | None = None
    ) -> None:
        for view in list(self._owners):
            view._bind_object_tree(obj)
            op: dict[str, Any] = {
                "op": "add_object",
                "parent_id": parent_id,
                "object": obj.to_spec(),
            }
            if index is not None:
                op["index"] = index
            view._emit_op(op)

    @property
    def background(self) -> str | None:
        raw = _resolve(self._background)
        return None if raw is None else str(raw)

    @background.setter
    def background(self, val: Any) -> None:
        self._background = val
        self._emit_op({"op": "update_scene", "background": self.background})

    @property
    def fog(self) -> Fog | FogExp2 | None:
        raw = _resolve(self._fog)
        if raw is not None and not isinstance(raw, (Fog, FogExp2)):
            raise TypeError(f"Scene.fog must be Fog, FogExp2, or None, got {type(raw).__name__}")
        return raw

    @fog.setter
    def fog(self, val: Fog | FogExp2 | None) -> None:
        if val is not None and not _is_reactive(val) and not isinstance(val, (Fog, FogExp2)):
            raise TypeError(f"Scene.fog must be Fog, FogExp2, or None, got {type(val).__name__}")
        old = self._fog
        if old is val:
            return
        self._detach_fog_ref(old)
        self._attach_fog_ref(val)
        resolved = self.fog
        self._emit_op({"op": "update_scene", "fog": resolved.to_spec() if resolved else None})

    @property
    def environment(self) -> Texture | None:
        return self._environment

    @environment.setter
    def environment(self, tex: Texture | None) -> None:
        if tex is not None and not isinstance(tex, Texture):
            raise TypeError(f"Scene.environment expects Texture or None, got {type(tex).__name__}")
        old = self._environment
        if old is tex:
            return
        self._environment = tex
        if tex is not None:
            tex._retain()
            for v in list(self._owners):
                v._register_texture(tex)
        self._emit_op({"op": "update_scene", "environment": tex.to_spec() if tex else None})
        if old is not None and old._release():
            old.dispose()

    def add(self, *objects: Object3D) -> Scene:
        for obj in objects:
            self.insert(len(self.children), obj)
        return self

    def insert(self, index: int, obj: Object3D) -> Scene:
        if self._disposed:
            raise RuntimeError("Cannot add objects to a disposed Scene.")
        prev_parent = obj.parent
        prev_scene = obj._scene_owner
        same_mounted_scene = prev_scene is self and bool(self._owners)

        if prev_parent is self:
            if obj in self.children:
                self.children.remove(obj)
            idx = max(0, min(index, len(self.children)))
            self.children.insert(idx, obj)
            if self._owners:
                self._emit_op(
                    {
                        "op": "reparent_object",
                        "object_id": obj.id,
                        "parent_id": None,
                        "index": idx,
                    }
                )
            return self

        if prev_parent is not None and isinstance(prev_parent, (Object3D, Scene)):
            prev_parent._detach_child_only(obj) if same_mounted_scene else prev_parent.remove(obj)

        obj.parent = self
        idx = max(0, min(index, len(self.children)))
        self.children.insert(idx, obj)
        obj._attach_scene(self)

        if same_mounted_scene:
            self._emit_op(
                {
                    "op": "reparent_object",
                    "object_id": obj.id,
                    "parent_id": None,
                    "index": idx,
                }
            )
        else:
            self._register_and_emit_add(parent_id=None, obj=obj, index=idx)
        return self

    def _detach_child_only(self, obj: Object3D) -> bool:
        if obj in self.children:
            self.children.remove(obj)
            obj.parent = None
            return True
        return False

    def remove(self, obj_or_id: Object3D | str) -> bool:
        tid = obj_or_id.id if isinstance(obj_or_id, Object3D) else str(obj_or_id)
        for idx, ch in enumerate(self.children):
            if ch.id == tid:
                self.children.pop(idx)
                ch.parent = None
                ch._attach_scene(None)
                self._emit_op({"op": "remove_object", "object_id": tid})
                return True
        return False

    def iter_objects(self) -> list[Object3D]:
        out: list[Object3D] = []

        def _walk(items: Sequence[Object3D]) -> None:
            for item in items:
                out.append(item)
                _walk(item.children)

        _walk(self.children)
        return out

    def find_by_id(self, obj_id: str) -> Object3D | None:
        for obj in self.iter_objects():
            if obj.id == obj_id:
                return obj
        return None

    def find_by_name(self, name: str) -> list[Object3D]:
        return [obj for obj in self.iter_objects() if obj.name == name]

    def traverse(self, fn: Callable[[Object3D], Any]) -> None:
        for ch in list(self.children):
            ch.traverse(fn)

    def dispose(self) -> None:
        if self._disposed:
            return
        self._disposed = True
        self._detach_fog_ref(self._fog)
        self._fog = None
        if self._environment is not None:
            env = self._environment
            self._environment = None
            if env._release():
                env.dispose()
        for ch in list(self.children):
            ch.dispose()
        self.children.clear()
        for view in list(self._owners):
            view.dispose()
        self._owners.clear()

    def to_spec(self) -> dict[str, Any]:
        fog_obj = self.fog
        spec: dict[str, Any] = {
            "id": self.id,
            "background": self.background,
            "fog": fog_obj.to_spec() if fog_obj is not None else None,
            "objects": [ch.to_spec() for ch in self.children],
        }
        if self._environment is not None:
            spec["environment"] = self._environment.to_spec()
        return spec


Scene3D = Scene


class View3D:
    """Interactive 3D viewport component rendered natively via WebGL/Three.js bridge."""

    def __init__(
        self,
        *,
        scene: Scene | None = None,
        camera: Camera3D | None = None,
        controls: OrbitControls | None = None,
        transform_controls: TransformControls | None = None,
        animations: Sequence[Animation3D] = (),
        width: int | float = 640,
        height: int | float = 400,
        responsive: bool = True,
        interactive: bool | None = None,
        hover_throttle_ms: int = 40,
        renderer_config: RendererConfig | None = None,
        antialias: bool | None = None,
        pixel_ratio_max: float | None = None,
        output_color_space: OutputColorSpace | None = None,
        tone_mapping: ToneMappingMode | None = None,
        tone_mapping_exposure: float | None = None,
        shadows_enabled: bool | None = None,
        shadow_type: ShadowMapType | None = None,
        class_name: str | None = None,
        style: dict[str, str | int | float] | None = None,
        test_id: str | None = None,
        key: str | None = None,
        on_ready: Callable[[dict[str, Any]], Any] | None = None,
        on_error: Callable[[dict[str, Any]], Any] | None = None,
        on_context_lost: Callable[[dict[str, Any]], Any] | None = None,
        on_context_restored: Callable[[dict[str, Any]], Any] | None = None,
        on_object_click: Callable[[PointerEvent3D], Any] | None = None,
        on_object_hover: Callable[[PointerEvent3D], Any] | None = None,
        on_pointer_miss: Callable[[PointerEvent3D], Any] | None = None,
    ) -> None:
        self.id = _next_3d_id("view3d")
        self.scene = scene or Scene()
        self._camera: Camera3D = camera or PerspectiveCamera()
        self._controls: OrbitControls | None = controls
        self._transform_controls: TransformControls | None = transform_controls
        self._animations: list[Animation3D] = list(animations)
        self.width = max(1, int(width))
        self.height = max(1, int(height))
        self.responsive = bool(responsive)
        self._interactive = interactive
        self.hover_throttle_ms = max(0, int(hover_throttle_ms))
        self.on_object_click = on_object_click
        self.on_object_hover = on_object_hover
        self.on_pointer_miss = on_pointer_miss

        base_cfg = renderer_config or RendererConfig()
        self.renderer_config = RendererConfig(
            antialias=base_cfg.antialias if antialias is None else bool(antialias),
            pixel_ratio_max=(
                base_cfg.pixel_ratio_max if pixel_ratio_max is None else float(pixel_ratio_max)
            ),
            output_color_space=(
                base_cfg.output_color_space if output_color_space is None else output_color_space
            ),
            tone_mapping=base_cfg.tone_mapping if tone_mapping is None else tone_mapping,
            tone_mapping_exposure=(
                base_cfg.tone_mapping_exposure
                if tone_mapping_exposure is None
                else float(tone_mapping_exposure)
            ),
            shadows_enabled=(
                base_cfg.shadows_enabled if shadows_enabled is None else bool(shadows_enabled)
            ),
            shadow_type=base_cfg.shadow_type if shadow_type is None else shadow_type,
        )
        self.antialias = self.renderer_config.antialias
        self.pixel_ratio_max = self.renderer_config.pixel_ratio_max
        self._tone_mapping: ToneMappingMode = self.renderer_config.tone_mapping
        self._tone_mapping_exposure: float = self.renderer_config.tone_mapping_exposure
        self._shadows_enabled: bool = self.renderer_config.shadows_enabled

        self.class_name = class_name
        self.style = dict(style or {})
        self.test_id = test_id
        self.key = key
        self._callbacks: dict[str, Callable[[dict[str, Any]], Any]] = {}
        for name, cb in (
            ("ready", on_ready),
            ("error", on_error),
            ("context_lost", on_context_lost),
            ("context_restored", on_context_restored),
        ):
            if cb is not None:
                self._callbacks[name] = cb

        self._mounted_id: str | None = None
        self._emit_batch_cb: Callable[[list[dict[str, Any]]], None] | None = None
        self._view_scope: Scope | None = None
        self._bound_object_ids: set[str] = set()
        self._bound_material_ids: set[str] = set()
        self._bound_geometry_ids: set[str] = set()
        self._bound_texture_ids: set[str] = set()
        self._paused = False
        self._binary_uploads_sent: int = 0

    @property
    def camera(self) -> Camera3D:
        return self._camera

    @camera.setter
    def camera(self, new_cam: Camera3D) -> None:
        if new_cam is self._camera:
            return
        old = self._camera
        if self in old._owners:
            old._owners.remove(self)
        self._camera = new_cam
        if self._mounted_id is not None:
            if self not in new_cam._owners:
                new_cam._owners.append(self)
            if self._view_scope is not None:
                new_cam._bind_reactive(self, self._view_scope)
            self._emit_op({"op": "set_camera", "camera": new_cam.to_spec()})

    @property
    def controls(self) -> OrbitControls | None:
        return self._controls

    @controls.setter
    def controls(self, new_ctrl: OrbitControls | None) -> None:
        old = self._controls
        if new_ctrl is old:
            return
        if old is not None and self in old._owners:
            old._owners.remove(self)
        self._controls = new_ctrl
        if new_ctrl is not None and self._mounted_id is not None and self not in new_ctrl._owners:
            new_ctrl._owners.append(self)
        if self._mounted_id is not None:
            self._emit_op(
                {
                    "op": "set_orbit_controls",
                    "controls": new_ctrl.to_spec() if new_ctrl is not None else None,
                }
            )

    @property
    def transform_controls(self) -> TransformControls | None:
        return self._transform_controls

    @transform_controls.setter
    def transform_controls(self, new_tc: TransformControls | None) -> None:
        old = self._transform_controls
        if new_tc is old:
            return
        if old is not None and self in old._owners:
            old._owners.remove(self)
        self._transform_controls = new_tc
        if new_tc is not None and self._mounted_id is not None and self not in new_tc._owners:
            new_tc._owners.append(self)
        if self._mounted_id is not None:
            self._emit_op(
                {
                    "op": "set_transform_controls",
                    "transform_controls": new_tc.to_spec() if new_tc is not None else None,
                }
            )

    def add_animation(self, anim: Animation3D) -> Animation3D:
        if anim not in self._animations:
            self._animations.append(anim)
            if self._mounted_id is not None:
                if self not in anim._owners:
                    anim._owners.append(self)
                self._emit_op({"op": "add_animation", "animation": anim.to_spec()})
        return anim

    def remove_animation(self, anim: Animation3D | str) -> bool:
        aid = anim if isinstance(anim, str) else anim.id
        for idx, item in enumerate(self._animations):
            if item.id == aid:
                self._animations.pop(idx)
                if self in item._owners:
                    item._owners.remove(self)
                if self._mounted_id is not None:
                    self._emit_op({"op": "remove_animation", "anim_id": aid})
                return True
        return False

    def _is_interactive_enabled(self) -> bool:
        if self._interactive is not None:
            return bool(self._interactive)
        cbs = (self.on_object_click, self.on_object_hover, self.on_pointer_miss)
        if any(cb is not None for cb in cbs):
            return True
        return any(obj._has_pointer_handlers() for obj in self.scene.iter_objects())

    @property
    def tone_mapping(self) -> ToneMappingMode:
        return self._tone_mapping

    @tone_mapping.setter
    def tone_mapping(self, val: ToneMappingMode) -> None:
        cfg = RendererConfig(tone_mapping=val)
        if cfg.tone_mapping == self._tone_mapping:
            return
        self._tone_mapping = cfg.tone_mapping
        self._emit_op({"op": "update_renderer", "tone_mapping": self._tone_mapping})

    @property
    def tone_mapping_exposure(self) -> float:
        return self._tone_mapping_exposure

    @tone_mapping_exposure.setter
    def tone_mapping_exposure(self, val: float) -> None:
        exp = _finite(val, "tone_mapping_exposure")
        if exp <= 0.0:
            raise ValueError("tone_mapping_exposure must be positive.")
        if exp == self._tone_mapping_exposure:
            return
        self._tone_mapping_exposure = exp
        self._emit_op({"op": "update_renderer", "tone_mapping_exposure": exp})

    @property
    def shadows_enabled(self) -> bool:
        return self._shadows_enabled

    @shadows_enabled.setter
    def shadows_enabled(self, val: bool) -> None:
        b = bool(val)
        if b == self._shadows_enabled:
            return
        self._shadows_enabled = b
        self._emit_op({"op": "update_renderer", "shadows_enabled": b})

    def _emit_op(self, op: dict[str, Any]) -> None:
        if self._mounted_id is not None and self._emit_batch_cb is not None:
            payload = dict(op)
            payload["view_id"] = self._mounted_id
            self._emit_batch_cb([payload])

    def _upload_geometry_binary(
        self, geom_id: str, header: dict[str, Any], raw_bytes: bytes
    ) -> None:
        self._binary_uploads_sent += 1
        vid = self._mounted_id or self.id
        _TRANSPORT.notify_binary("view3d", "upload_geometry", [vid, geom_id, header], raw_bytes)

    def _register_geometry(self, geom: BufferGeometry) -> None:
        if self not in geom._owners:
            geom._owners.append(self)
        if geom.id not in self._bound_geometry_ids:
            self._bound_geometry_ids.add(geom.id)
            if geom.kind == "buffer" and geom.attributes:
                header, raw = geom.pack_binary()
                self._upload_geometry_binary(geom.id, header, raw)

    def _register_texture(self, tex: Texture) -> None:
        if self not in tex._owners:
            tex._owners.append(self)
        if tex.id not in self._bound_texture_ids:
            self._bound_texture_ids.add(tex.id)
            if isinstance(tex, DataTexture):
                self._binary_uploads_sent += 1
                vid = self._mounted_id or self.id
                _TRANSPORT.notify_binary(
                    "view3d", "upload_texture", [vid, tex.id, tex.to_spec()], tex.to_bytes()
                )

    def _register_material(self, mat: Material3D) -> None:
        scope = self._view_scope
        if self not in mat._owners:
            mat._owners.append(self)
        for tex in mat._textures.values():
            if tex is not None:
                self._register_texture(tex)
        if scope is not None and mat.id not in self._bound_material_ids:
            self._bound_material_ids.add(mat.id)
            mat._bind_reactive(self, scope)

    def pause(self) -> None:
        self._paused = True
        self._emit_op({"op": "pause"})

    def resume(self) -> None:
        self._paused = False
        self._emit_op({"op": "resume"})

    def request_render(self) -> None:
        self._emit_op({"op": "request_render"})

    def dispose(self) -> None:
        self._emit_op({"op": "dispose"})
        self._detach()

    def _detach(self) -> None:
        if self in self.scene._owners:
            self.scene._owners.remove(self)
        if self in self._camera._owners:
            self._camera._owners.remove(self)
        if self._controls is not None and self in self._controls._owners:
            self._controls._owners.remove(self)
        if self._transform_controls is not None and self in self._transform_controls._owners:
            self._transform_controls._owners.remove(self)
        for anim in self._animations:
            if self in anim._owners:
                anim._owners.remove(self)
        if self.scene._environment is not None and self in self.scene._environment._owners:
            self.scene._environment._owners.remove(self)
        for obj in self.scene.iter_objects():
            if isinstance(obj, _RenderableObject3D):
                if self in obj.material._owners:
                    obj.material._owners.remove(self)
                for tex in obj.material._textures.values():
                    if tex is not None and self in tex._owners:
                        tex._owners.remove(self)
                if self in obj.geometry._owners:
                    obj.geometry._owners.remove(self)
        self._mounted_id = None
        self._emit_batch_cb = None
        self._view_scope = None
        self._bound_object_ids.clear()
        self._bound_material_ids.clear()
        self._bound_geometry_ids.clear()
        self._bound_texture_ids.clear()

    def _bind_object_tree(self, obj: Object3D) -> None:
        scope = self._view_scope
        if scope is None:
            return
        obj._lifecycle_state = "mounted"
        if obj.id not in self._bound_object_ids:
            self._bound_object_ids.add(obj.id)
            with use_scope(scope):
                for attr_name, raw_field in (
                    ("position", obj._position),
                    ("rotation", obj._rotation),
                    ("quaternion", obj._quaternion),
                    ("scale", obj._scale),
                    ("visible", obj._visible),
                    ("cast_shadow", obj._cast_shadow),
                    ("receive_shadow", obj._receive_shadow),
                ):
                    if _is_reactive(raw_field):
                        first = True

                        def _watch_obj(
                            o: Object3D = obj, k: str = attr_name, src: Any = raw_field
                        ) -> None:
                            nonlocal first
                            resolved = _resolve(src)
                            if k in ("visible", "cast_shadow", "receive_shadow"):
                                val: Any = bool(resolved)
                            elif k == "quaternion":
                                val = list(_quat_tuple(resolved))
                            else:
                                val = list(_vec3_tuple(resolved, k))
                            if first:
                                first = False
                                return
                            self._emit_op({"op": "update_object", "object_id": o.id, k: val})

                        Effect(_watch_obj)

            bind_extra = getattr(obj, "_bind_extra_reactive", None)
            if callable(bind_extra):
                bind_extra(self, scope)

        if isinstance(obj, _RenderableObject3D):
            self._register_material(obj.material)
            self._register_geometry(obj.geometry)

        for ch in obj.children:
            self._bind_object_tree(ch)

    def _bind_reactive_to_scope(
        self,
        node_id: str,
        scope: Scope,
        emit_ops: Callable[[list[dict[str, Any]]], None],
    ) -> dict[str, Any]:
        self._mounted_id = node_id
        self._emit_batch_cb = emit_ops
        self._view_scope = scope
        if self not in self.scene._owners:
            self.scene._owners.append(self)
        if self not in self._camera._owners:
            self._camera._owners.append(self)
        if self._controls is not None and self not in self._controls._owners:
            self._controls._owners.append(self)
        if self._transform_controls is not None and self not in self._transform_controls._owners:
            self._transform_controls._owners.append(self)
        for anim in self._animations:
            if self not in anim._owners:
                anim._owners.append(self)
        if self.scene._environment is not None:
            self._register_texture(self.scene._environment)

        with use_scope(scope):
            if _is_reactive(self.scene._background):
                first_bg = True

                def _watch_bg() -> None:
                    nonlocal first_bg
                    bg = self.scene.background
                    if first_bg:
                        first_bg = False
                        return
                    self._emit_op({"op": "update_scene", "background": bg})

                Effect(_watch_bg)

            if _is_reactive(self.scene._fog):
                first_fog = True

                def _watch_fog() -> None:
                    nonlocal first_fog
                    fg = self.scene.fog
                    if first_fog:
                        first_fog = False
                        return
                    self._emit_op({"op": "update_scene", "fog": fg.to_spec() if fg else None})

                Effect(_watch_fog)

            self._camera._bind_reactive(self, scope)

        for obj in self.scene.children:
            self._bind_object_tree(obj)

        def _cleanup() -> None:
            emit_ops([{"op": "dispose", "view_id": node_id}])
            self._detach()

        scope.on_cleanup(_cleanup)
        return {
            "width": self.width,
            "height": self.height,
            "responsive": self.responsive,
            "interactive": self._is_interactive_enabled(),
            "hover_throttle_ms": self.hover_throttle_ms,
            "antialias": self.antialias,
            "pixel_ratio_max": self.pixel_ratio_max,
            "output_color_space": self.renderer_config.output_color_space,
            "tone_mapping": self._tone_mapping,
            "tone_mapping_exposure": self._tone_mapping_exposure,
            "shadows_enabled": self._shadows_enabled,
            "shadow_type": self.renderer_config.shadow_type,
            "renderer": {
                **self.renderer_config.to_spec(),
                "tone_mapping": self._tone_mapping,
                "tone_mapping_exposure": self._tone_mapping_exposure,
                "shadows_enabled": self._shadows_enabled,
            },
            "scene": self.scene.to_spec(),
            "camera": self._camera.to_spec(),
            "orbit_controls": self._controls.to_spec() if self._controls is not None else None,
            "transform_controls": (
                self._transform_controls.to_spec()
                if self._transform_controls is not None
                else None
            ),
            "animations": [a.to_spec() for a in self._animations],
        }

    def _build_pointer_event(self, ev_name: str, payload: dict[str, Any]) -> PointerEvent3D:
        oid = payload.get("object_id")
        obj = self.scene.find_by_id(str(oid)) if oid else None
        raw_pt = payload.get("point")
        pt = Vector3(float(raw_pt[0]), float(raw_pt[1]), float(raw_pt[2])) if raw_pt else None
        raw_n = payload.get("normal")
        norm = Vector3(float(raw_n[0]), float(raw_n[1]), float(raw_n[2])) if raw_n else None
        raw_uv = payload.get("uv")
        uv = (float(raw_uv[0]), float(raw_uv[1])) if raw_uv else None
        dist = float(payload["distance"]) if payload.get("distance") is not None else None
        fidx = int(payload["face_index"]) if payload.get("face_index") is not None else None
        iid = int(payload["instance_id"]) if payload.get("instance_id") is not None else None
        hit = (
            RayHit(
                object_id=str(oid),
                object=obj,
                point=pt or Vector3(),
                distance=dist or 0.0,
                normal=norm,
                uv=uv,
                face_index=fidx,
                instance_id=iid,
            )
            if oid
            else None
        )
        raw_ndc = payload.get("ndc") or [0.0, 0.0]
        return PointerEvent3D(
            name=ev_name,
            object_id=str(oid) if oid else None,
            object=obj,
            hit=hit,
            point=pt,
            normal=norm,
            distance=dist,
            uv=uv,
            face_index=fidx,
            instance_id=iid,
            button=int(payload.get("button", 0)),
            shift_key=bool(payload.get("shift_key", False)),
            ctrl_key=bool(payload.get("ctrl_key", False)),
            alt_key=bool(payload.get("alt_key", False)),
            meta_key=bool(payload.get("meta_key", False)),
            ndc=(float(raw_ndc[0]), float(raw_ndc[1])),
        )

    def handle_raw_event(self, payload: dict[str, Any]) -> None:
        name = str(payload.get("name", ""))
        if name in ("controls_start", "controls_change", "controls_end"):
            self._camera._sync_from_browser(
                position=payload.get("camera_position"),
                target=payload.get("target"),
                zoom=payload.get("zoom"),
            )
            if self._controls is not None:
                self._controls._sync_from_browser(payload)
                cb = getattr(self._controls, name.replace("controls_", "on_"), None)
                if cb is not None:
                    cb(payload)
            return

        if name in ("transform_change", "transform_object_change", "transform_dragging"):
            oid = payload.get("object_id")
            if oid:
                obj = self.scene.find_by_id(str(oid))
                if obj is not None:
                    obj._sync_transform_from_browser(
                        position=payload.get("position"),
                        rotation=payload.get("rotation"),
                        scale=payload.get("scale"),
                    )
            if self._transform_controls is not None:
                cb_map = {
                    "transform_change": self._transform_controls.on_change,
                    "transform_object_change": self._transform_controls.on_object_change,
                    "transform_dragging": self._transform_controls.on_dragging_changed,
                }
                cb = cb_map.get(name)
                if cb is not None:
                    cb(payload)
            return

        if name in ("model_loaded", "model_error"):
            oid = payload.get("object_id")
            if oid:
                obj = self.scene.find_by_id(str(oid))
                handler = getattr(obj, "_handle_loader_event", None)
                if callable(handler):
                    handler(payload)
            return

        if name in ("animation_finished", "animation_loop"):
            aid = str(payload.get("anim_id", ""))
            for anim in self._animations:
                if anim.id == aid:
                    anim._handle_event(payload)
            return

        if name in (
            "pointer_click",
            "pointer_dblclick",
            "pointer_down",
            "pointer_up",
            "pointer_move",
            "pointer_enter",
            "pointer_leave",
        ):
            ev_key = "click" if name == "pointer_click" else (
                "dblclick" if name == "pointer_dblclick" else name
            )
            ev = self._build_pointer_event(ev_key, payload)
            if ev.object is not None:
                attr = f"on_{ev_key}" if not ev_key.startswith("on_") else ev_key
                obj_cb = getattr(ev.object, attr, None)
                if obj_cb is not None:
                    obj_cb(ev)
                if name == "pointer_click" and self.on_object_click is not None:
                    self.on_object_click(ev)
                elif name == "pointer_enter" and self.on_object_hover is not None:
                    self.on_object_hover(ev)
            elif name == "pointer_click" and self.on_pointer_miss is not None:
                self.on_pointer_miss(ev)
            return

        cb = self._callbacks.get(name)
        if cb is not None:
            cb(payload)

    def to_vnode(self) -> VNode:
        return VNode(
            "View3D",
            {
                "_view3d": self,
                "width": self.width,
                "height": self.height,
                "responsive": self.responsive,
                "class_name": self.class_name,
                "style": self.style,
                "test_id": self.test_id,
            },
            key=self.key,
        )


__all__ = [
    "THREE_ENGINE_VERSION",
    "AxesHelper",
    "BasicMaterial",
    "BoxGeometry",
    "BufferGeometry",
    "Camera3D",
    "CapsuleGeometry",
    "ConeGeometry",
    "CylinderGeometry",
    "DataTexture",
    "Fog",
    "FogExp2",
    "GridHelper",
    "Group",
    "InstancedMesh",
    "Line",
    "LineBasicMaterial",
    "Material",
    "Material3D",
    "Mesh",
    "NormalMaterial",
    "Object3D",
    "OrbitControls",
    "OrthographicCamera",
    "PerspectiveCamera",
    "PhongMaterial",
    "PlaneGeometry",
    "Points",
    "PointsMaterial",
    "RendererConfig",
    "Scene",
    "Scene3D",
    "SphereGeometry",
    "StandardMaterial",
    "Texture",
    "TorusGeometry",
    "TransformControls",
    "View3D",
]
