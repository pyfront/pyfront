"""3D transformation mathematics (`Vector3`, `Euler`, `Quaternion`, `Matrix4`).

Conventions:
- Right-handed Cartesian coordinates (+X right, +Y up, +Z toward viewer),
  matching WebGL / Three.js conventions.
- `Euler` and `Object3D.rotation` use **radians** by default. Explicit degree helpers
  (`Euler.from_degrees`, `Euler.to_degrees`, `Quaternion.from_euler_degrees`,
  `Object3D.rotation_degrees`) are provided so units are never ambiguous.
- `Matrix4` stores 16 floats in **column-major** order matching WebGL uniforms.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from typing import Any


def _finite(v: Any, name: str) -> float:
    f = float(v)
    if not math.isfinite(f):
        raise ValueError(f"{name} must be finite, got {v!r}")
    return f


def _clamp(v: float, lo: float, hi: float) -> float:
    return lo if v < lo else (hi if v > hi else v)


@dataclass(frozen=True, slots=True)
class Vector3:
    """Immutable 3D Euclidean vector `(x, y, z)`."""

    x: float = 0.0
    y: float = 0.0
    z: float = 0.0

    def __post_init__(self) -> None:
        object.__setattr__(self, "x", _finite(self.x, "Vector3.x"))
        object.__setattr__(self, "y", _finite(self.y, "Vector3.y"))
        object.__setattr__(self, "z", _finite(self.z, "Vector3.z"))

    @classmethod
    def coerce(cls, value: Vector3 | Sequence[float | int], name: str = "vector") -> Vector3:
        if isinstance(value, Vector3):
            return value
        items = tuple(value)
        if len(items) != 3:
            raise ValueError(f"{name} must have exactly 3 components, got {len(items)}")
        return cls(float(items[0]), float(items[1]), float(items[2]))

    def to_tuple(self) -> tuple[float, float, float]:
        return (self.x, self.y, self.z)

    def __iter__(self) -> Iterator[float]:
        yield self.x
        yield self.y
        yield self.z

    def __len__(self) -> int:
        return 3

    def __getitem__(self, idx: int) -> float:
        return self.to_tuple()[idx]

    def __add__(self, other: Vector3 | Sequence[float | int]) -> Vector3:
        o = Vector3.coerce(other)
        return Vector3(self.x + o.x, self.y + o.y, self.z + o.z)

    def __sub__(self, other: Vector3 | Sequence[float | int]) -> Vector3:
        o = Vector3.coerce(other)
        return Vector3(self.x - o.x, self.y - o.y, self.z - o.z)

    def __neg__(self) -> Vector3:
        return Vector3(-self.x, -self.y, -self.z)

    def __mul__(self, scalar: float | int) -> Vector3:
        s = _finite(scalar, "scalar")
        return Vector3(self.x * s, self.y * s, self.z * s)

    def __rmul__(self, scalar: float | int) -> Vector3:
        return self.__mul__(scalar)

    def __truediv__(self, scalar: float | int) -> Vector3:
        s = _finite(scalar, "scalar")
        if abs(s) <= 1e-15:
            raise ZeroDivisionError("Cannot divide Vector3 by zero.")
        return Vector3(self.x / s, self.y / s, self.z / s)

    def length_sq(self) -> float:
        return self.x * self.x + self.y * self.y + self.z * self.z

    def length(self) -> float:
        return math.sqrt(self.length_sq())

    def normalize(self) -> Vector3:
        mag = self.length()
        if mag <= 1e-15:
            return Vector3(0.0, 0.0, 0.0)
        return Vector3(self.x / mag, self.y / mag, self.z / mag)

    def dot(self, other: Vector3 | Sequence[float | int]) -> float:
        o = Vector3.coerce(other)
        return self.x * o.x + self.y * o.y + self.z * o.z

    def cross(self, other: Vector3 | Sequence[float | int]) -> Vector3:
        o = Vector3.coerce(other)
        return Vector3(
            self.y * o.z - self.z * o.y,
            self.z * o.x - self.x * o.z,
            self.x * o.y - self.y * o.x,
        )

    def distance_to(self, other: Vector3 | Sequence[float | int]) -> float:
        return (self - Vector3.coerce(other)).length()

    def lerp(self, other: Vector3 | Sequence[float | int], alpha: float) -> Vector3:
        o = Vector3.coerce(other)
        t = _finite(alpha, "alpha")
        return Vector3(
            self.x + (o.x - self.x) * t,
            self.y + (o.y - self.y) * t,
            self.z + (o.z - self.z) * t,
        )

    def approx_eq(self, other: Vector3 | Sequence[float | int], tol: float = 1e-6) -> bool:
        o = Vector3.coerce(other)
        return (
            abs(self.x - o.x) <= tol
            and abs(self.y - o.y) <= tol
            and abs(self.z - o.z) <= tol
        )


VALID_EULER_ORDERS = ("XYZ", "YXZ", "ZXY", "ZYX", "YZX", "XZY")


@dataclass(frozen=True, slots=True)
class Euler:
    """3D Euler angles `(x, y, z)` stored in **radians** with explicit rotation order."""

    x: float = 0.0
    y: float = 0.0
    z: float = 0.0
    order: str = "XYZ"

    def __post_init__(self) -> None:
        object.__setattr__(self, "x", _finite(self.x, "Euler.x"))
        object.__setattr__(self, "y", _finite(self.y, "Euler.y"))
        object.__setattr__(self, "z", _finite(self.z, "Euler.z"))
        ord_up = str(self.order).upper()
        if ord_up not in VALID_EULER_ORDERS:
            raise ValueError(
                f"Invalid Euler order {self.order!r}; expected one of {VALID_EULER_ORDERS}"
            )
        object.__setattr__(self, "order", ord_up)

    @classmethod
    def from_degrees(
        cls, x: float = 0.0, y: float = 0.0, z: float = 0.0, order: str = "XYZ"
    ) -> Euler:
        return cls(
            math.radians(_finite(x, "deg_x")),
            math.radians(_finite(y, "deg_y")),
            math.radians(_finite(z, "deg_z")),
            order=order,
        )

    @classmethod
    def coerce(cls, value: Euler | Sequence[float | int], name: str = "rotation") -> Euler:
        if isinstance(value, Euler):
            return value
        items = tuple(value)
        if len(items) != 3:
            raise ValueError(f"{name} must have exactly 3 components, got {len(items)}")
        return cls(float(items[0]), float(items[1]), float(items[2]))

    def to_tuple(self) -> tuple[float, float, float]:
        return (self.x, self.y, self.z)

    def to_degrees(self) -> tuple[float, float, float]:
        return (math.degrees(self.x), math.degrees(self.y), math.degrees(self.z))

    def to_quaternion(self) -> Quaternion:
        return Quaternion.from_euler(self)


@dataclass(frozen=True, slots=True)
class Quaternion:
    """Unit-ready 3D rotation quaternion `(x, y, z, w)` with identity `(0, 0, 0, 1)`."""

    x: float = 0.0
    y: float = 0.0
    z: float = 0.0
    w: float = 1.0

    def __post_init__(self) -> None:
        object.__setattr__(self, "x", _finite(self.x, "Quaternion.x"))
        object.__setattr__(self, "y", _finite(self.y, "Quaternion.y"))
        object.__setattr__(self, "z", _finite(self.z, "Quaternion.z"))
        object.__setattr__(self, "w", _finite(self.w, "Quaternion.w"))

    @classmethod
    def identity(cls) -> Quaternion:
        return cls(0.0, 0.0, 0.0, 1.0)

    @classmethod
    def coerce(cls, value: Quaternion | Sequence[float | int]) -> Quaternion:
        if isinstance(value, Quaternion):
            return value
        items = tuple(value)
        if len(items) != 4:
            raise ValueError(f"Quaternion expects 4 components (x,y,z,w), got {len(items)}")
        return cls(float(items[0]), float(items[1]), float(items[2]), float(items[3]))

    @classmethod
    def from_axis_angle(
        cls, axis: Vector3 | Sequence[float | int], angle_radians: float
    ) -> Quaternion:
        u = Vector3.coerce(axis, "axis").normalize()
        half = 0.5 * _finite(angle_radians, "angle_radians")
        s = math.sin(half)
        return cls(u.x * s, u.y * s, u.z * s, math.cos(half)).normalize()

    @classmethod
    def from_euler(cls, euler: Euler | Sequence[float | int]) -> Quaternion:
        e = Euler.coerce(euler)
        c1 = math.cos(e.x * 0.5)
        c2 = math.cos(e.y * 0.5)
        c3 = math.cos(e.z * 0.5)
        s1 = math.sin(e.x * 0.5)
        s2 = math.sin(e.y * 0.5)
        s3 = math.sin(e.z * 0.5)
        if e.order == "XYZ":
            return cls(
                s1 * c2 * c3 + c1 * s2 * s3,
                c1 * s2 * c3 - s1 * c2 * s3,
                c1 * c2 * s3 + s1 * s2 * c3,
                c1 * c2 * c3 - s1 * s2 * s3,
            )
        if e.order == "YXZ":
            return cls(
                s1 * c2 * c3 + c1 * s2 * s3,
                c1 * s2 * c3 - s1 * c2 * s3,
                c1 * c2 * s3 - s1 * s2 * c3,
                c1 * c2 * c3 + s1 * s2 * s3,
            )
        if e.order == "ZXY":
            return cls(
                s1 * c2 * c3 - c1 * s2 * s3,
                c1 * s2 * c3 + s1 * c2 * s3,
                c1 * c2 * s3 + s1 * s2 * c3,
                c1 * c2 * c3 - s1 * s2 * s3,
            )
        if e.order == "ZYX":
            return cls(
                s1 * c2 * c3 - c1 * s2 * s3,
                c1 * s2 * c3 + s1 * c2 * s3,
                c1 * c2 * s3 - s1 * s2 * c3,
                c1 * c2 * c3 + s1 * s2 * s3,
            )
        if e.order == "YZX":
            return cls(
                s1 * c2 * c3 + c1 * s2 * s3,
                c1 * s2 * c3 + s1 * c2 * s3,
                c1 * c2 * s3 - s1 * s2 * c3,
                c1 * c2 * c3 - s1 * s2 * s3,
            )
        # XZY
        return cls(
            s1 * c2 * c3 - c1 * s2 * s3,
            c1 * s2 * c3 - s1 * c2 * s3,
            c1 * c2 * s3 + s1 * s2 * c3,
            c1 * c2 * c3 + s1 * s2 * s3,
        )

    @classmethod
    def from_euler_degrees(
        cls, x: float = 0.0, y: float = 0.0, z: float = 0.0, order: str = "XYZ"
    ) -> Quaternion:
        return cls.from_euler(Euler.from_degrees(x, y, z, order=order))

    def to_tuple(self) -> tuple[float, float, float, float]:
        return (self.x, self.y, self.z, self.w)

    def length(self) -> float:
        return math.sqrt(self.x * self.x + self.y * self.y + self.z * self.z + self.w * self.w)

    def normalize(self) -> Quaternion:
        mag = self.length()
        if mag <= 1e-15:
            return Quaternion.identity()
        inv = 1.0 / mag
        return Quaternion(self.x * inv, self.y * inv, self.z * inv, self.w * inv)

    def conjugate(self) -> Quaternion:
        return Quaternion(-self.x, -self.y, -self.z, self.w)

    def inverse(self) -> Quaternion:
        norm_sq = self.x * self.x + self.y * self.y + self.z * self.z + self.w * self.w
        if norm_sq <= 1e-15:
            return Quaternion.identity()
        inv = 1.0 / norm_sq
        return Quaternion(-self.x * inv, -self.y * inv, -self.z * inv, self.w * inv)

    def dot(self, other: Quaternion) -> float:
        return self.x * other.x + self.y * other.y + self.z * other.z + self.w * other.w

    def multiply(self, other: Quaternion) -> Quaternion:
        ax, ay, az, aw = self.x, self.y, self.z, self.w
        bx, by, bz, bw = other.x, other.y, other.z, other.w
        return Quaternion(
            aw * bx + ax * bw + ay * bz - az * by,
            aw * by + ay * bw + az * bx - ax * bz,
            aw * bz + az * bw + ax * by - ay * bx,
            aw * bw - ax * bx - ay * by - az * bz,
        )

    def __matmul__(self, other: Quaternion) -> Quaternion:
        return self.multiply(other)

    def transform_vector(self, v: Vector3 | Sequence[float | int]) -> Vector3:
        vec = Vector3.coerce(v)
        ix = self.w * vec.x + self.y * vec.z - self.z * vec.y
        iy = self.w * vec.y + self.z * vec.x - self.x * vec.z
        iz = self.w * vec.z + self.x * vec.y - self.y * vec.x
        iw = -self.x * vec.x - self.y * vec.y - self.z * vec.z
        return Vector3(
            ix * self.w + iw * -self.x + iy * -self.z - iz * -self.y,
            iy * self.w + iw * -self.y + iz * -self.x - ix * -self.z,
            iz * self.w + iw * -self.z + ix * -self.y - iy * -self.x,
        )

    def slerp(self, other: Quaternion, t: float) -> Quaternion:
        u = _finite(t, "t")
        if u <= 0.0:
            return self.normalize()
        if u >= 1.0:
            return other.normalize()
        q1 = self.normalize()
        q2 = other.normalize()
        cos_half = q1.dot(q2)
        if cos_half < 0.0:
            q2 = Quaternion(-q2.x, -q2.y, -q2.z, -q2.w)
            cos_half = -cos_half
        if cos_half >= 0.9995:
            return Quaternion(
                q1.x + u * (q2.x - q1.x),
                q1.y + u * (q2.y - q1.y),
                q1.z + u * (q2.z - q1.z),
                q1.w + u * (q2.w - q1.w),
            ).normalize()
        sin_half = math.sqrt(max(0.0, 1.0 - cos_half * cos_half))
        half_theta = math.atan2(sin_half, cos_half)
        ra = math.sin((1.0 - u) * half_theta) / sin_half
        rb = math.sin(u * half_theta) / sin_half
        return Quaternion(
            q1.x * ra + q2.x * rb,
            q1.y * ra + q2.y * rb,
            q1.z * ra + q2.z * rb,
            q1.w * ra + q2.w * rb,
        )

    def to_euler(self, order: str = "XYZ") -> Euler:
        mat = Matrix4.compose(Vector3(0.0, 0.0, 0.0), self.normalize(), Vector3(1.0, 1.0, 1.0))
        return mat.to_euler(order=order)


@dataclass(frozen=True, slots=True)
class Matrix4:
    """Immutable 4x4 column-major 3D transformation matrix matching WebGL/Three.js order."""

    elements: tuple[float, ...] = (
        1.0, 0.0, 0.0, 0.0,
        0.0, 1.0, 0.0, 0.0,
        0.0, 0.0, 1.0, 0.0,
        0.0, 0.0, 0.0, 1.0,
    )

    def __post_init__(self) -> None:
        tup = tuple(_finite(v, f"Matrix4[{i}]") for i, v in enumerate(self.elements))
        if len(tup) != 16:
            raise ValueError(f"Matrix4 expects 16 elements, got {len(tup)}")
        object.__setattr__(self, "elements", tup)

    @classmethod
    def identity(cls) -> Matrix4:
        return cls()

    @classmethod
    def translation(cls, x: float, y: float, z: float) -> Matrix4:
        return cls((
            1.0, 0.0, 0.0, 0.0,
            0.0, 1.0, 0.0, 0.0,
            0.0, 0.0, 1.0, 0.0,
            float(x), float(y), float(z), 1.0,
        ))

    @classmethod
    def scaling(cls, sx: float, sy: float, sz: float) -> Matrix4:
        return cls((
            float(sx), 0.0, 0.0, 0.0,
            0.0, float(sy), 0.0, 0.0,
            0.0, 0.0, float(sz), 0.0,
            0.0, 0.0, 0.0, 1.0,
        ))

    @classmethod
    def rotation_quaternion(cls, q: Quaternion) -> Matrix4:
        return cls.compose(Vector3(0.0, 0.0, 0.0), q, Vector3(1.0, 1.0, 1.0))

    @classmethod
    def rotation_euler(cls, euler: Euler | Sequence[float | int]) -> Matrix4:
        return cls.rotation_quaternion(Quaternion.from_euler(euler))

    @classmethod
    def compose(
        cls,
        position: Vector3 | Sequence[float | int],
        quaternion: Quaternion | Sequence[float | int],
        scale: Vector3 | Sequence[float | int],
    ) -> Matrix4:
        p = Vector3.coerce(position, "position")
        q = Quaternion.coerce(quaternion).normalize()
        s = Vector3.coerce(scale, "scale")

        x, y, z, w = q.x, q.y, q.z, q.w
        x2, y2, z2 = x + x, y + y, z + z
        xx, xy, xz = x * x2, x * y2, x * z2
        yy, yz, zz = y * y2, y * z2, z * z2
        wx, wy, wz = w * x2, w * y2, w * z2

        sx, sy, sz = s.x, s.y, s.z
        return cls((
            (1.0 - (yy + zz)) * sx, (xy + wz) * sx, (xz - wy) * sx, 0.0,
            (xy - wz) * sy, (1.0 - (xx + zz)) * sy, (yz + wx) * sy, 0.0,
            (xz + wy) * sz, (yz - wx) * sz, (1.0 - (xx + yy)) * sz, 0.0,
            p.x, p.y, p.z, 1.0,
        ))

    def multiply(self, other: Matrix4) -> Matrix4:
        ae = self.elements
        be = other.elements
        out = [0.0] * 16
        for col in range(4):
            b0 = be[col * 4]
            b1 = be[col * 4 + 1]
            b2 = be[col * 4 + 2]
            b3 = be[col * 4 + 3]
            for row in range(4):
                out[col * 4 + row] = (
                    ae[row] * b0
                    + ae[4 + row] * b1
                    + ae[8 + row] * b2
                    + ae[12 + row] * b3
                )
        return Matrix4(tuple(out))

    def __matmul__(self, other: Matrix4) -> Matrix4:
        return self.multiply(other)

    def determinant(self) -> float:
        m = self.elements
        n11, n21, n31, n41 = m[0], m[1], m[2], m[3]
        n12, n22, n32, n42 = m[4], m[5], m[6], m[7]
        n13, n23, n33, n43 = m[8], m[9], m[10], m[11]
        n14, n24, n34, n44 = m[12], m[13], m[14], m[15]
        t11 = (
            n23 * n34 * n42 - n24 * n33 * n42 + n24 * n32 * n43
            - n22 * n34 * n43 - n23 * n32 * n44 + n22 * n33 * n44
        )
        t12 = (
            n14 * n33 * n42 - n13 * n34 * n42 - n14 * n32 * n43
            + n12 * n34 * n43 + n13 * n32 * n44 - n12 * n33 * n44
        )
        t13 = (
            n13 * n24 * n42 - n14 * n23 * n42 + n14 * n22 * n43
            - n12 * n24 * n43 - n13 * n22 * n44 + n12 * n23 * n44
        )
        t14 = (
            n14 * n23 * n32 - n13 * n24 * n32 - n14 * n22 * n33
            + n12 * n24 * n33 + n13 * n22 * n34 - n12 * n23 * n34
        )
        return n11 * t11 + n21 * t12 + n31 * t13 + n41 * t14

    def inverse(self) -> Matrix4:
        m = self.elements
        n11, n21, n31, n41 = m[0], m[1], m[2], m[3]
        n12, n22, n32, n42 = m[4], m[5], m[6], m[7]
        n13, n23, n33, n43 = m[8], m[9], m[10], m[11]
        n14, n24, n34, n44 = m[12], m[13], m[14], m[15]

        t11 = (
            n23 * n34 * n42 - n24 * n33 * n42 + n24 * n32 * n43
            - n22 * n34 * n43 - n23 * n32 * n44 + n22 * n33 * n44
        )
        t12 = (
            n14 * n33 * n42 - n13 * n34 * n42 - n14 * n32 * n43
            + n12 * n34 * n43 + n13 * n32 * n44 - n12 * n33 * n44
        )
        t13 = (
            n13 * n24 * n42 - n14 * n23 * n42 + n14 * n22 * n43
            - n12 * n24 * n43 - n13 * n22 * n44 + n12 * n23 * n44
        )
        t14 = (
            n14 * n23 * n32 - n13 * n24 * n32 - n14 * n22 * n33
            + n12 * n24 * n33 + n13 * n22 * n34 - n12 * n23 * n34
        )
        det = n11 * t11 + n21 * t12 + n31 * t13 + n41 * t14
        if abs(det) <= 1e-14:
            raise ZeroDivisionError("Matrix4 is singular and cannot be inverted.")
        inv = 1.0 / det

        out = (
            t11 * inv,
            (
                n24 * n33 * n41 - n23 * n34 * n41 - n24 * n31 * n43
                + n21 * n34 * n43 + n23 * n31 * n44 - n21 * n33 * n44
            ) * inv,
            (
                n22 * n34 * n41 - n24 * n32 * n41 + n24 * n31 * n42
                - n21 * n34 * n42 - n22 * n31 * n44 + n21 * n32 * n44
            ) * inv,
            (
                n23 * n32 * n41 - n22 * n33 * n41 - n23 * n31 * n42
                + n21 * n33 * n42 + n22 * n31 * n43 - n21 * n32 * n43
            ) * inv,
            t12 * inv,
            (
                n13 * n34 * n41 - n14 * n33 * n41 + n14 * n31 * n43
                - n11 * n34 * n43 - n13 * n31 * n44 + n11 * n33 * n44
            ) * inv,
            (
                n14 * n32 * n41 - n12 * n34 * n41 - n14 * n31 * n42
                + n11 * n34 * n42 + n12 * n31 * n44 - n11 * n32 * n44
            ) * inv,
            (
                n12 * n33 * n41 - n13 * n32 * n41 + n13 * n31 * n42
                - n11 * n33 * n42 - n12 * n31 * n43 + n11 * n32 * n43
            ) * inv,
            t13 * inv,
            (
                n14 * n23 * n41 - n13 * n24 * n41 - n14 * n21 * n43
                + n11 * n24 * n43 + n13 * n21 * n44 - n11 * n23 * n44
            ) * inv,
            (
                n12 * n24 * n41 - n14 * n22 * n41 + n14 * n21 * n42
                - n11 * n24 * n42 - n12 * n21 * n44 + n11 * n22 * n44
            ) * inv,
            (
                n13 * n22 * n41 - n12 * n23 * n41 - n13 * n21 * n42
                + n11 * n23 * n42 + n12 * n21 * n43 - n11 * n22 * n43
            ) * inv,
            t14 * inv,
            (
                n13 * n24 * n31 - n14 * n23 * n31 + n14 * n21 * n33
                - n11 * n24 * n33 - n13 * n21 * n34 + n11 * n23 * n34
            ) * inv,
            (
                n14 * n22 * n31 - n12 * n24 * n31 - n14 * n21 * n32
                + n11 * n24 * n32 + n12 * n21 * n34 - n11 * n22 * n34
            ) * inv,
            (
                n12 * n23 * n31 - n13 * n22 * n31 + n13 * n21 * n32
                - n11 * n23 * n32 - n12 * n21 * n33 + n11 * n22 * n33
            ) * inv,
        )
        return Matrix4(out)

    def decompose(self) -> tuple[Vector3, Quaternion, Vector3]:
        m = self.elements
        sx = math.hypot(m[0], m[1], m[2])
        sy = math.hypot(m[4], m[5], m[6])
        sz = math.hypot(m[8], m[9], m[10])
        if self.determinant() < 0.0:
            sx = -sx
        pos = Vector3(m[12], m[13], m[14])

        inv_sx = 1.0 / sx if abs(sx) > 1e-15 else 0.0
        inv_sy = 1.0 / sy if abs(sy) > 1e-15 else 0.0
        inv_sz = 1.0 / sz if abs(sz) > 1e-15 else 0.0
        m11, m21, m31 = m[0] * inv_sx, m[1] * inv_sx, m[2] * inv_sx
        m12, m22, m32 = m[4] * inv_sy, m[5] * inv_sy, m[6] * inv_sy
        m13, m23, m33 = m[8] * inv_sz, m[9] * inv_sz, m[10] * inv_sz

        trace = m11 + m22 + m33
        if trace > 0.0:
            s = 0.5 / math.sqrt(trace + 1.0)
            qw = 0.25 / s
            qx = (m32 - m23) * s
            qy = (m13 - m31) * s
            qz = (m21 - m12) * s
        elif m11 > m22 and m11 > m33:
            s = 2.0 * math.sqrt(max(1e-15, 1.0 + m11 - m22 - m33))
            qw = (m32 - m23) / s
            qx = 0.25 * s
            qy = (m12 + m21) / s
            qz = (m13 + m31) / s
        elif m22 > m33:
            s = 2.0 * math.sqrt(max(1e-15, 1.0 + m22 - m11 - m33))
            qw = (m13 - m31) / s
            qx = (m12 + m21) / s
            qy = 0.25 * s
            qz = (m23 + m32) / s
        else:
            s = 2.0 * math.sqrt(max(1e-15, 1.0 + m33 - m11 - m22))
            qw = (m21 - m12) / s
            qx = (m13 + m31) / s
            qy = (m23 + m32) / s
            qz = 0.25 * s
        return pos, Quaternion(qx, qy, qz, qw).normalize(), Vector3(sx, sy, sz)

    def to_euler(self, order: str = "XYZ") -> Euler:
        m = self.elements
        # Unscale columns defensively in case matrix contains non-unit scale
        _, q, _ = self.decompose()
        rm = Matrix4.compose(Vector3(0.0, 0.0, 0.0), q, Vector3(1.0, 1.0, 1.0)).elements
        m11, m21, m31 = rm[0], rm[1], rm[2]
        m12, m22, m32 = rm[4], rm[5], rm[6]
        m13, m23, m33 = rm[8], rm[9], rm[10]
        _ = m  # reference input elements
        ord_up = str(order).upper()
        if ord_up == "XYZ":
            y = math.asin(_clamp(m13, -1.0, 1.0))
            if abs(m13) < 0.9999999:
                x = math.atan2(-m23, m33)
                z = math.atan2(-m12, m11)
            else:
                x = math.atan2(m32, m22)
                z = 0.0
            return Euler(x, y, z, "XYZ")
        if ord_up == "YXZ":
            x = math.asin(-_clamp(m23, -1.0, 1.0))
            if abs(m23) < 0.9999999:
                y = math.atan2(m13, m33)
                z = math.atan2(m21, m22)
            else:
                y = math.atan2(-m31, m11)
                z = 0.0
            return Euler(x, y, z, "YXZ")
        if ord_up == "ZYX":
            y = math.asin(-_clamp(m31, -1.0, 1.0))
            if abs(m31) < 0.9999999:
                x = math.atan2(m32, m33)
                z = math.atan2(m21, m11)
            else:
                x = 0.0
                z = math.atan2(-m12, m22)
            return Euler(x, y, z, "ZYX")
        if ord_up == "ZXY":
            x = math.asin(_clamp(m32, -1.0, 1.0))
            if abs(m32) < 0.9999999:
                y = math.atan2(-m31, m33)
                z = math.atan2(-m12, m22)
            else:
                y = 0.0
                z = math.atan2(m21, m11)
            return Euler(x, y, z, "ZXY")
        if ord_up == "YZX":
            z = math.asin(_clamp(m21, -1.0, 1.0))
            if abs(m21) < 0.9999999:
                x = math.atan2(-m23, m22)
                y = math.atan2(-m31, m11)
            else:
                x = 0.0
                y = math.atan2(m13, m33)
            return Euler(x, y, z, "YZX")
        if ord_up == "XZY":
            z = math.asin(-_clamp(m12, -1.0, 1.0))
            if abs(m12) < 0.9999999:
                x = math.atan2(m32, m22)
                y = math.atan2(m13, m11)
            else:
                x = math.atan2(-m23, m33)
                y = 0.0
            return Euler(x, y, z, "XZY")
        raise ValueError(f"Unsupported Euler order: {order!r}")

    def transform_point(self, v: Vector3 | Sequence[float | int]) -> Vector3:
        p = Vector3.coerce(v)
        m = self.elements
        w = m[3] * p.x + m[7] * p.y + m[11] * p.z + m[15]
        inv_w = 1.0 / w if abs(w) > 1e-15 else 1.0
        return Vector3(
            (m[0] * p.x + m[4] * p.y + m[8] * p.z + m[12]) * inv_w,
            (m[1] * p.x + m[5] * p.y + m[9] * p.z + m[13]) * inv_w,
            (m[2] * p.x + m[6] * p.y + m[10] * p.z + m[14]) * inv_w,
        )

    def transform_direction(self, v: Vector3 | Sequence[float | int]) -> Vector3:
        d = Vector3.coerce(v)
        m = self.elements
        return Vector3(
            m[0] * d.x + m[4] * d.y + m[8] * d.z,
            m[1] * d.x + m[5] * d.y + m[9] * d.z,
            m[2] * d.x + m[6] * d.y + m[10] * d.z,
        )


def pack_mat4_iter(matrices: Iterable[Matrix4]) -> tuple[float, ...]:
    out: list[float] = []
    for m in matrices:
        out.extend(m.elements)
    return tuple(out)
