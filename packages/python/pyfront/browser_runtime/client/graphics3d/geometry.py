"""3D Geometry Primitives and Binary-Backed Custom `BufferGeometry`.

All built-in primitives validate dimensions and segment counts strictly. Custom
`BufferGeometry` packs numeric buffers directly into `array` binary blobs
(`float32` / `uint32`) so large vertex/index meshes transfer via Web Worker
Transferable `ArrayBuffer` without JSON float arrays.
"""

from __future__ import annotations

import math
from array import array
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from .math3d import Vector3

if TYPE_CHECKING:
    from .core import View3D

_GEOM_SEQ = 0


def _next_geom_id() -> str:
    global _GEOM_SEQ
    _GEOM_SEQ += 1
    return f"geom_{_GEOM_SEQ}"


def _pos_float(v: Any, name: str) -> float:
    f = float(v)
    if not math.isfinite(f) or f <= 0.0:
        raise ValueError(f"{name} must be a positive finite number, got {v!r}")
    return f


def _nonneg_float(v: Any, name: str) -> float:
    f = float(v)
    if not math.isfinite(f) or f < 0.0:
        raise ValueError(f"{name} must be a non-negative finite number, got {v!r}")
    return f


def _finite_float(v: Any, name: str) -> float:
    f = float(v)
    if not math.isfinite(f):
        raise ValueError(f"{name} must be finite, got {v!r}")
    return f


def _min_int(v: Any, minimum: int, name: str) -> int:
    iv = int(v)
    if iv < minimum:
        raise ValueError(f"{name} must be >= {minimum}, got {v!r}")
    return iv


@dataclass(frozen=True, slots=True)
class BoundingBox3D:
    """Axis-aligned 3D bounding box."""

    min: Vector3
    max: Vector3

    @property
    def center(self) -> Vector3:
        return (self.min + self.max) * 0.5

    @property
    def size(self) -> Vector3:
        return self.max - self.min


@dataclass(frozen=True, slots=True)
class BoundingSphere3D:
    """3D bounding sphere `(center, radius)`."""

    center: Vector3
    radius: float


class BufferAttribute:
    """Compact typed numeric buffer (`float32`, `uint32`, or `uint16`) for geometry attributes."""

    def __init__(
        self,
        data: (
            Sequence[float | int]
            | Sequence[Sequence[float | int]]
            | bytes
            | bytearray
            | memoryview
        ),
        item_size: int = 3,
        *,
        dtype: str = "float32",
        normalized: bool = False,
    ) -> None:
        self.item_size = _min_int(item_size, 1, "item_size")
        if dtype not in ("float32", "uint32", "uint16"):
            raise ValueError(f"Unsupported attribute dtype {dtype!r}")
        self.dtype = dtype
        self.normalized = bool(normalized)
        typecode = "f" if dtype == "float32" else ("I" if dtype == "uint32" else "H")

        if isinstance(data, (bytes, bytearray, memoryview)):
            arr = array(typecode)
            arr.frombytes(bytes(data))
            self._arr = arr
        else:
            flat: list[float | int] = []
            for item in data:
                if isinstance(item, Vector3):
                    flat.extend((item.x, item.y, item.z))
                elif isinstance(item, Sequence):
                    flat.extend(item)
                else:
                    flat.append(item)
            if typecode == "f":
                self._arr = array("f", (float(x) for x in flat))
            else:
                self._arr = array(typecode, (int(x) for x in flat))

        if len(self._arr) % self.item_size != 0:
            raise ValueError(
                f"Attribute length {len(self._arr)} is not divisible by item_size={self.item_size}"
            )

    @property
    def count(self) -> int:
        return len(self._arr) // self.item_size

    @property
    def values(self) -> array[Any]:
        return self._arr

    def to_bytes(self) -> bytes:
        return self._arr.tobytes()

    def byte_length(self) -> int:
        return len(self._arr) * self._arr.itemsize


class BufferGeometry:
    """Python-owned 3D geometry descriptor with shared-reference lifecycle and binary upload."""

    kind: str = "buffer"

    def __init__(
        self,
        *,
        positions: Any | None = None,
        normals: Any | None = None,
        uvs: Any | None = None,
        indices: Any | None = None,
        id: str | None = None,
    ) -> None:
        self.id = id or _next_geom_id()
        self.attributes: dict[str, BufferAttribute] = {}
        self.index: BufferAttribute | None = None
        self.bounding_box: BoundingBox3D | None = None
        self.bounding_sphere: BoundingSphere3D | None = None
        self._owners: list[View3D] = []
        self._mesh_ref_count: int = 0
        self._disposed: bool = False
        self._version: int = 0

        if positions is not None:
            self.set_attribute("position", positions, 3)
        if normals is not None:
            self.set_attribute("normal", normals, 3)
        if uvs is not None:
            self.set_attribute("uv", uvs, 2)
        if indices is not None:
            self.set_index(indices)

    @property
    def disposed(self) -> bool:
        return self._disposed

    @property
    def ref_count(self) -> int:
        return self._mesh_ref_count

    def _retain(self) -> None:
        self._mesh_ref_count += 1
        self._disposed = False

    def _release(self) -> bool:
        """Decrement active mesh reference count; returns True only when zero meshes remain."""
        if self._mesh_ref_count > 0:
            self._mesh_ref_count -= 1
        return self._mesh_ref_count == 0

    def set_attribute(
        self,
        name: str,
        data: Any,
        item_size: int = 3,
        *,
        dtype: str = "float32",
    ) -> BufferAttribute:
        attr = (
            data
            if isinstance(data, BufferAttribute)
            else BufferAttribute(data, item_size=item_size, dtype=dtype)
        )
        self.attributes[name] = attr
        self._version += 1
        self.bounding_box = None
        self.bounding_sphere = None
        if self._owners:
            self._notify_binary_upload()
        return attr

    def update_attribute(self, name: str, data: Any, item_size: int = 3) -> BufferAttribute:
        """Dynamically replace/update a vertex attribute and push binary buffer to mounted views."""
        return self.set_attribute(name, data, item_size=item_size)

    def get_attribute(self, name: str) -> BufferAttribute | None:
        return self.attributes.get(name)

    def set_index(self, indices: Any, *, dtype: str = "uint32") -> BufferAttribute:
        attr = (
            indices
            if isinstance(indices, BufferAttribute)
            else BufferAttribute(indices, item_size=1, dtype=dtype)
        )
        self.index = attr
        self._version += 1
        if self._owners:
            self._notify_binary_upload()
        return attr

    def compute_bounding_box(self) -> BoundingBox3D:
        pos = self.attributes.get("position")
        if pos is None or pos.count == 0:
            box = BoundingBox3D(Vector3(0, 0, 0), Vector3(0, 0, 0))
            self.bounding_box = box
            return box
        arr = pos.values
        min_x = max_x = float(arr[0])
        min_y = max_y = float(arr[1])
        min_z = max_z = float(arr[2])
        for i in range(0, len(arr), 3):
            x, y, z = float(arr[i]), float(arr[i + 1]), float(arr[i + 2])
            if x < min_x:
                min_x = x
            elif x > max_x:
                max_x = x
            if y < min_y:
                min_y = y
            elif y > max_y:
                max_y = y
            if z < min_z:
                min_z = z
            elif z > max_z:
                max_z = z
        box = BoundingBox3D(Vector3(min_x, min_y, min_z), Vector3(max_x, max_y, max_z))
        self.bounding_box = box
        return box

    def get_bounding_box(self) -> BoundingBox3D:
        """Return cached/computed bounds for buffers or analytic bounds for primitives."""
        if self.bounding_box is not None:
            return self.bounding_box
        if "position" in self.attributes:
            return self.compute_bounding_box()
        if isinstance(self, BoxGeometry):
            hx, hy, hz = self.width * 0.5, self.height * 0.5, self.depth * 0.5
            box = BoundingBox3D(Vector3(-hx, -hy, -hz), Vector3(hx, hy, hz))
        elif isinstance(self, SphereGeometry):
            r = self.radius
            box = BoundingBox3D(Vector3(-r, -r, -r), Vector3(r, r, r))
        elif isinstance(self, PlaneGeometry):
            hx, hy = self.width * 0.5, self.height * 0.5
            box = BoundingBox3D(Vector3(-hx, -hy, -1e-4), Vector3(hx, hy, 1e-4))
        elif isinstance(self, CylinderGeometry):
            r = max(self.radius_top, self.radius_bottom)
            hy = self.height * 0.5
            box = BoundingBox3D(Vector3(-r, -hy, -r), Vector3(r, hy, r))
        elif isinstance(self, ConeGeometry):
            r, hy = self.radius, self.height * 0.5
            box = BoundingBox3D(Vector3(-r, -hy, -r), Vector3(r, hy, r))
        elif isinstance(self, TorusGeometry):
            rr, tt = self.radius + self.tube, self.tube
            box = BoundingBox3D(Vector3(-rr, -rr, -tt), Vector3(rr, rr, tt))
        elif isinstance(self, CapsuleGeometry):
            r = self.radius
            hy = self.length * 0.5 + r
            box = BoundingBox3D(Vector3(-r, -hy, -r), Vector3(r, hy, r))
        else:
            box = BoundingBox3D(Vector3(-0.5, -0.5, -0.5), Vector3(0.5, 0.5, 0.5))
        self.bounding_box = box
        return box

    def compute_bounding_sphere(self) -> BoundingSphere3D:
        box = self.bounding_box or self.compute_bounding_box()
        center = box.center
        pos = self.attributes.get("position")
        max_sq = 0.0
        if pos is not None:
            arr = pos.values
            cx, cy, cz = center.x, center.y, center.z
            for i in range(0, len(arr), 3):
                dx = float(arr[i]) - cx
                dy = float(arr[i + 1]) - cy
                dz = float(arr[i + 2]) - cz
                dsq = dx * dx + dy * dy + dz * dz
                if dsq > max_sq:
                    max_sq = dsq
        sphere = BoundingSphere3D(center=center, radius=math.sqrt(max_sq))
        self.bounding_sphere = sphere
        return sphere

    def pack_binary(self) -> tuple[dict[str, Any], bytes]:
        """Pack geometry attributes and index buffer into a single contiguous binary blob."""
        chunks: list[bytes] = []
        layout: dict[str, dict[str, Any]] = {}
        offset = 0
        for name, attr in self.attributes.items():
            raw = attr.to_bytes()
            chunks.append(raw)
            layout[name] = {
                "offset": offset,
                "length": len(attr.values),
                "byte_length": len(raw),
                "item_size": attr.item_size,
                "dtype": attr.dtype,
                "normalized": attr.normalized,
            }
            offset += len(raw)
        idx_meta: dict[str, Any] | None = None
        if self.index is not None:
            raw_idx = self.index.to_bytes()
            chunks.append(raw_idx)
            idx_meta = {
                "offset": offset,
                "length": len(self.index.values),
                "byte_length": len(raw_idx),
                "dtype": self.index.dtype,
            }
            offset += len(raw_idx)
        header = {
            "id": self.id,
            "version": self._version,
            "attributes": layout,
            "index": idx_meta,
        }
        return header, b"".join(chunks)

    def _notify_binary_upload(self) -> None:
        header, payload = self.pack_binary()
        for view in list(self._owners):
            view._upload_geometry_binary(self.id, header, payload)

    def dispose(self, *, force: bool = False) -> bool:
        """Dispose geometry if unreferenced (or when `force=True`)."""
        if self._disposed:
            return False
        if not force and self._mesh_ref_count > 0:
            return False
        self._disposed = True
        for view in list(self._owners):
            view._emit_op({"op": "dispose_geometry", "geometry_id": self.id})
        self._owners.clear()
        return True

    def to_spec(self) -> dict[str, Any]:
        return {"id": self.id, "kind": self.kind, "version": self._version}


class BoxGeometry(BufferGeometry):
    """Axis-aligned box primitive."""

    kind = "box"

    def __init__(
        self,
        width: float = 1.0,
        height: float = 1.0,
        depth: float = 1.0,
        *,
        width_segments: int = 1,
        height_segments: int = 1,
        depth_segments: int = 1,
        id: str | None = None,
    ) -> None:
        super().__init__(id=id)
        self.width = _pos_float(width, "width")
        self.height = _pos_float(height, "height")
        self.depth = _pos_float(depth, "depth")
        self.width_segments = _min_int(width_segments, 1, "width_segments")
        self.height_segments = _min_int(height_segments, 1, "height_segments")
        self.depth_segments = _min_int(depth_segments, 1, "depth_segments")

    def to_spec(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "width": self.width,
            "height": self.height,
            "depth": self.depth,
            "width_segments": self.width_segments,
            "height_segments": self.height_segments,
            "depth_segments": self.depth_segments,
        }


class SphereGeometry(BufferGeometry):
    """UV sphere primitive."""

    kind = "sphere"

    def __init__(
        self,
        radius: float = 0.5,
        *,
        width_segments: int = 24,
        height_segments: int = 16,
        phi_start: float = 0.0,
        phi_length: float = math.tau,
        theta_start: float = 0.0,
        theta_length: float = math.pi,
        id: str | None = None,
    ) -> None:
        super().__init__(id=id)
        self.radius = _pos_float(radius, "radius")
        self.width_segments = _min_int(width_segments, 3, "width_segments")
        self.height_segments = _min_int(height_segments, 2, "height_segments")
        self.phi_start = _finite_float(phi_start, "phi_start")
        self.phi_length = _pos_float(phi_length, "phi_length")
        self.theta_start = _finite_float(theta_start, "theta_start")
        self.theta_length = _pos_float(theta_length, "theta_length")

    def to_spec(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "radius": self.radius,
            "width_segments": self.width_segments,
            "height_segments": self.height_segments,
            "phi_start": self.phi_start,
            "phi_length": self.phi_length,
            "theta_start": self.theta_start,
            "theta_length": self.theta_length,
        }


class PlaneGeometry(BufferGeometry):
    """Flat XY plane primitive."""

    kind = "plane"

    def __init__(
        self,
        width: float = 1.0,
        height: float = 1.0,
        *,
        width_segments: int = 1,
        height_segments: int = 1,
        id: str | None = None,
    ) -> None:
        super().__init__(id=id)
        self.width = _pos_float(width, "width")
        self.height = _pos_float(height, "height")
        self.width_segments = _min_int(width_segments, 1, "width_segments")
        self.height_segments = _min_int(height_segments, 1, "height_segments")

    def to_spec(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "width": self.width,
            "height": self.height,
            "width_segments": self.width_segments,
            "height_segments": self.height_segments,
        }


class CylinderGeometry(BufferGeometry):
    """Cylinder / frustum primitive."""

    kind = "cylinder"

    def __init__(
        self,
        radius_top: float = 0.5,
        radius_bottom: float = 0.5,
        height: float = 1.0,
        *,
        radial_segments: int = 24,
        height_segments: int = 1,
        open_ended: bool = False,
        id: str | None = None,
    ) -> None:
        super().__init__(id=id)
        self.radius_top = _nonneg_float(radius_top, "radius_top")
        self.radius_bottom = _nonneg_float(radius_bottom, "radius_bottom")
        if self.radius_top <= 0.0 and self.radius_bottom <= 0.0:
            raise ValueError("CylinderGeometry requires radius_top or radius_bottom > 0.")
        self.height = _pos_float(height, "height")
        self.radial_segments = _min_int(radial_segments, 3, "radial_segments")
        self.height_segments = _min_int(height_segments, 1, "height_segments")
        self.open_ended = bool(open_ended)

    def to_spec(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "radius_top": self.radius_top,
            "radius_bottom": self.radius_bottom,
            "height": self.height,
            "radial_segments": self.radial_segments,
            "height_segments": self.height_segments,
            "open_ended": self.open_ended,
        }


class ConeGeometry(BufferGeometry):
    """Cone primitive."""

    kind = "cone"

    def __init__(
        self,
        radius: float = 0.5,
        height: float = 1.0,
        *,
        radial_segments: int = 24,
        height_segments: int = 1,
        open_ended: bool = False,
        id: str | None = None,
    ) -> None:
        super().__init__(id=id)
        self.radius = _pos_float(radius, "radius")
        self.height = _pos_float(height, "height")
        self.radial_segments = _min_int(radial_segments, 3, "radial_segments")
        self.height_segments = _min_int(height_segments, 1, "height_segments")
        self.open_ended = bool(open_ended)

    def to_spec(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "radius": self.radius,
            "height": self.height,
            "radial_segments": self.radial_segments,
            "height_segments": self.height_segments,
            "open_ended": self.open_ended,
        }


class TorusGeometry(BufferGeometry):
    """Torus / ring primitive."""

    kind = "torus"

    def __init__(
        self,
        radius: float = 0.5,
        tube: float = 0.2,
        *,
        radial_segments: int = 16,
        tubular_segments: int = 32,
        arc: float = math.tau,
        id: str | None = None,
    ) -> None:
        super().__init__(id=id)
        self.radius = _pos_float(radius, "radius")
        self.tube = _pos_float(tube, "tube")
        self.radial_segments = _min_int(radial_segments, 3, "radial_segments")
        self.tubular_segments = _min_int(tubular_segments, 3, "tubular_segments")
        self.arc = _pos_float(arc, "arc")

    def to_spec(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "radius": self.radius,
            "tube": self.tube,
            "radial_segments": self.radial_segments,
            "tubular_segments": self.tubular_segments,
            "arc": self.arc,
        }


class CapsuleGeometry(BufferGeometry):
    """Capsule primitive."""

    kind = "capsule"

    def __init__(
        self,
        radius: float = 0.35,
        length: float = 0.8,
        *,
        cap_segments: int = 8,
        radial_segments: int = 16,
        id: str | None = None,
    ) -> None:
        super().__init__(id=id)
        self.radius = _pos_float(radius, "radius")
        self.length = _pos_float(length, "length")
        self.cap_segments = _min_int(cap_segments, 1, "cap_segments")
        self.radial_segments = _min_int(radial_segments, 3, "radial_segments")

    def to_spec(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "radius": self.radius,
            "length": self.length,
            "cap_segments": self.cap_segments,
            "radial_segments": self.radial_segments,
        }
