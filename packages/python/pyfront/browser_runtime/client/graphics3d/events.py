"""Python-Owned 3D Raycasting, Selection & Pointer Event Abstractions (Phase H4.4)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

from ..reactive import State
from .math3d import Vector3, _finite

if TYPE_CHECKING:
    from .core import Object3D, Scene

PointerEventName = Literal[
    "click",
    "dblclick",
    "pointer_down",
    "pointer_up",
    "pointer_move",
    "pointer_enter",
    "pointer_leave",
]


@dataclass(frozen=True, slots=True)
class RayHit:
    """Typed intersection record returned from browser picking or Python raycasts."""

    object_id: str
    object: Object3D | None
    point: Vector3
    distance: float
    normal: Vector3 | None = None
    uv: tuple[float, float] | None = None
    face_index: int | None = None
    instance_id: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "object_id": self.object_id,
            "point": list(self.point.to_tuple()),
            "distance": self.distance,
            "normal": list(self.normal.to_tuple()) if self.normal is not None else None,
            "uv": list(self.uv) if self.uv is not None else None,
            "face_index": self.face_index,
            "instance_id": self.instance_id,
        }


@dataclass(frozen=True, slots=True)
class PointerEvent3D:
    """Rich 3D pointer event delivered to `Object3D` and `View3D` handlers."""

    name: str
    object_id: str | None
    object: Object3D | None
    hit: RayHit | None
    point: Vector3 | None
    normal: Vector3 | None
    distance: float | None
    uv: tuple[float, float] | None = None
    face_index: int | None = None
    instance_id: int | None = None
    button: int = 0
    shift_key: bool = False
    ctrl_key: bool = False
    alt_key: bool = False
    meta_key: bool = False
    ndc: tuple[float, float] = (0.0, 0.0)


class Ray3:
    """3D mathematical ray supporting sphere & axis-aligned bounding box intersection."""

    def __init__(self, origin: Any = (0.0, 0.0, 0.0), direction: Any = (0.0, 0.0, -1.0)) -> None:
        self.origin = Vector3.coerce(origin, "Ray3.origin")
        d = Vector3.coerce(direction, "Ray3.direction")
        if d.length() <= 1e-12:
            raise ValueError("Ray3 direction cannot be zero-length.")
        self.direction = d.normalize()

    def at(self, t: float) -> Vector3:
        dist = _finite(t, "Ray3.at(t)")
        return self.origin + self.direction * dist

    def intersect_sphere(
        self, center: Any, radius: float
    ) -> tuple[float, Vector3, Vector3] | None:
        """Return `(distance, point, normal)` or `None` if missed."""
        r = _finite(radius, "radius")
        if r <= 0.0:
            return None
        c = Vector3.coerce(center, "center")
        oc = self.origin - c
        b = oc.dot(self.direction)
        c_term = oc.dot(oc) - r * r
        disc = b * b - c_term
        if disc < 0.0:
            return None
        sq = math.sqrt(disc)
        t = -b - sq
        if t < 0.0:
            t = -b + sq
        if t < 0.0:
            return None
        pt = self.at(t)
        normal = (pt - c).normalize()
        return (t, pt, normal)

    def intersect_aabb(
        self, box_min: Any, box_max: Any
    ) -> tuple[float, Vector3, Vector3] | None:
        """Slab intersection returning `(distance, point, normal)` or `None`."""
        bmin = Vector3.coerce(box_min, "box_min")
        bmax = Vector3.coerce(box_max, "box_max")
        tmin = -math.inf
        tmax = math.inf
        hit_axis = -1
        hit_sign = 0.0

        origins = (self.origin.x, self.origin.y, self.origin.z)
        dirs = (self.direction.x, self.direction.y, self.direction.z)
        mins = (bmin.x, bmin.y, bmin.z)
        maxs = (bmax.x, bmax.y, bmax.z)

        for axis in range(3):
            o, d, lo, hi = origins[axis], dirs[axis], mins[axis], maxs[axis]
            if abs(d) < 1e-12:
                if o < lo or o > hi:
                    return None
                continue
            inv_d = 1.0 / d
            t1 = (lo - o) * inv_d
            t2 = (hi - o) * inv_d
            sign = -1.0 if d >= 0.0 else 1.0
            if t1 > t2:
                t1, t2 = t2, t1
            if t1 > tmin:
                tmin = t1
                hit_axis = axis
                hit_sign = sign
            if t2 < tmax:
                tmax = t2
            if tmin > tmax:
                return None

        if tmax < 0.0 or hit_axis == -1:
            return None
        t = tmin if tmin >= 0.0 else tmax
        if t < 0.0:
            return None
        pt = self.at(t)
        nx = hit_sign if hit_axis == 0 else 0.0
        ny = hit_sign if hit_axis == 1 else 0.0
        nz = hit_sign if hit_axis == 2 else 0.0
        return (t, pt, Vector3(nx, ny, nz))


def raycast_scene(
    scene: Scene,
    origin: Any,
    direction: Any,
    *,
    only_pickable: bool = True,
) -> list[RayHit]:
    """Cast a Python-side ray against scene objects' world-space bounding boxes."""
    ray = Ray3(origin, direction)
    hits: list[RayHit] = []
    for obj in scene.iter_objects():
        if not obj.visible or (only_pickable and not getattr(obj, "pickable", True)):
            continue
        geom = getattr(obj, "geometry", None)
        if geom is None:
            continue
        bb = geom.get_bounding_box()
        wm = obj.world_matrix()
        corners = [
            wm.transform_point((x, y, z))
            for x in (bb.min.x, bb.max.x)
            for y in (bb.min.y, bb.max.y)
            for z in (bb.min.z, bb.max.z)
        ]
        wmin = (
            min(c.x for c in corners),
            min(c.y for c in corners),
            min(c.z for c in corners),
        )
        wmax = (
            max(c.x for c in corners),
            max(c.y for c in corners),
            max(c.z for c in corners),
        )
        res = ray.intersect_aabb(wmin, wmax)
        if res is not None:
            dist, pt, normal = res
            hits.append(
                RayHit(
                    object_id=obj.id,
                    object=obj,
                    point=pt,
                    distance=dist,
                    normal=normal,
                )
            )
    hits.sort(key=lambda h: h.distance)
    return hits


class Selection3D:
    """Reactive single or multi-object 3D selection state helper."""

    def __init__(self, *, multi: bool = False) -> None:
        self.multi = bool(multi)
        self.selected_ids: State[tuple[str, ...]] = State(())

    @property
    def primary_id(self) -> str | None:
        ids = self.selected_ids.value
        return ids[0] if ids else None

    def is_selected(self, obj_or_id: Object3D | str) -> bool:
        oid = obj_or_id if isinstance(obj_or_id, str) else obj_or_id.id
        return oid in self.selected_ids.value

    def select(self, obj_or_id: Object3D | str, *, additive: bool = False) -> None:
        oid = obj_or_id if isinstance(obj_or_id, str) else obj_or_id.id
        cur = self.selected_ids.peek()
        if (self.multi or additive) and oid not in cur:
            self.selected_ids.set((*cur, oid))
        else:
            self.selected_ids.set((oid,))

    def toggle(self, obj_or_id: Object3D | str) -> None:
        oid = obj_or_id if isinstance(obj_or_id, str) else obj_or_id.id
        cur = self.selected_ids.peek()
        if oid in cur:
            self.selected_ids.set(tuple(item for item in cur if item != oid))
        else:
            self.select(oid, additive=self.multi)

    def deselect(self, obj_or_id: Object3D | str) -> None:
        oid = obj_or_id if isinstance(obj_or_id, str) else obj_or_id.id
        cur = self.selected_ids.peek()
        if oid in cur:
            self.selected_ids.set(tuple(item for item in cur if item != oid))

    def clear(self) -> None:
        if self.selected_ids.peek():
            self.selected_ids.set(())


__all__ = ["PointerEvent3D", "PointerEventName", "Ray3", "RayHit", "Selection3D", "raycast_scene"]
