"""Python-owned 3D Texture Abstractions and Procedural `DataTexture` Support.

Color-space rules:
- Color & emissive maps default to `"srgb"`.
- Data maps (normal, roughness, metalness, alpha) must use `"linear"` (or `"no_color"`)
  so the WebGL renderer does not apply sRGB-to-linear gamma decoding to scalar data.
- Remote `http://` / `https://` URLs are rejected by default to respect PyFront's offline
  and strict CSP model (`connect-src 'self'`). Local `/assets/...` paths, `data:` / `blob:`
  URIs, and in-memory `DataTexture` RGBA buffers are supported.
"""

from __future__ import annotations

import base64
import math
from typing import TYPE_CHECKING, Any, Literal

from ..browser import _TRANSPORT

if TYPE_CHECKING:
    from .core import View3D

ColorSpace = Literal["srgb", "linear", "no_color"]
WrappingMode = Literal["clamp", "repeat", "mirror"]
FilterMode = Literal["linear", "nearest", "mipmap_linear"]

_TEX_SEQ = 0


def _next_tex_id() -> str:
    global _TEX_SEQ
    _TEX_SEQ += 1
    return f"tex_{_TEX_SEQ}"


def _finite(v: Any, name: str) -> float:
    f = float(v)
    if not math.isfinite(f):
        raise ValueError(f"{name} must be finite, got {v!r}")
    return f


def _validate_source(src: str | None) -> str | None:
    if src is None:
        return None
    s = str(src).strip()
    if not s:
        raise ValueError("Texture source URL cannot be empty.")
    low = s.lower()
    if low.startswith(("http://", "https://", "javascript:", "vbscript:")):
        raise ValueError(
            f"External or unsafe texture URI {s!r} is disallowed; "
            "use a local project path ('/assets/...'), 'data:' / 'blob:' URI, or DataTexture."
        )
    return s


class Texture:
    """Python-owned 2D texture descriptor with explicit color-space and sampling state."""

    kind: str = "image"

    def __init__(
        self,
        source: str | None = None,
        *,
        width: int | None = None,
        height: int | None = None,
        color_space: ColorSpace = "srgb",
        wrap_s: WrappingMode = "clamp",
        wrap_t: WrappingMode = "clamp",
        min_filter: FilterMode = "mipmap_linear",
        mag_filter: Literal["linear", "nearest"] = "linear",
        repeat: tuple[float, float] = (1.0, 1.0),
        offset: tuple[float, float] = (0.0, 0.0),
        rotation: float = 0.0,
        flip_y: bool = True,
        anisotropy: int = 1,
        name: str = "",
        id: str | None = None,
    ) -> None:
        if color_space not in ("srgb", "linear", "no_color"):
            raise ValueError(f"Unsupported texture color_space {color_space!r}")
        if wrap_s not in ("clamp", "repeat", "mirror"):
            raise ValueError(f"Unsupported wrap_s {wrap_s!r}")
        if wrap_t not in ("clamp", "repeat", "mirror"):
            raise ValueError(f"Unsupported wrap_t {wrap_t!r}")
        if min_filter not in ("linear", "nearest", "mipmap_linear"):
            raise ValueError(f"Unsupported min_filter {min_filter!r}")
        if mag_filter not in ("linear", "nearest"):
            raise ValueError(f"Unsupported mag_filter {mag_filter!r}")

        self.id = id or _next_tex_id()
        self.name = name
        self.source = _validate_source(source)
        self.width = int(width) if width is not None else None
        self.height = int(height) if height is not None else None
        if self.width is not None and self.width <= 0:
            raise ValueError("Texture width must be positive.")
        if self.height is not None and self.height <= 0:
            raise ValueError("Texture height must be positive.")

        self.color_space: ColorSpace = color_space
        self.wrap_s: WrappingMode = wrap_s
        self.wrap_t: WrappingMode = wrap_t
        self.min_filter: FilterMode = min_filter
        self.mag_filter: Literal["linear", "nearest"] = mag_filter
        self.repeat = (_finite(repeat[0], "repeat[0]"), _finite(repeat[1], "repeat[1]"))
        self.offset = (_finite(offset[0], "offset[0]"), _finite(offset[1], "offset[1]"))
        self.rotation = _finite(rotation, "rotation")
        self.flip_y = bool(flip_y)
        self.anisotropy = max(1, int(anisotropy))

        self._owners: list[View3D] = []
        self._ref_count: int = 0
        self._disposed: bool = False

    @classmethod
    def from_file(cls, path: str, **kwargs: Any) -> Texture:
        """Load a local project texture file served safely from `/assets/...` (Phase H4.5)."""
        raw = str(path or "").strip()
        if not raw:
            raise ValueError("Texture file path cannot be empty.")
        low = raw.lower()
        if low.startswith(("http://", "https://", "javascript:", "vbscript:", "file://")):
            raise ValueError(
                f"External or unsafe texture URI {raw!r} is disallowed; "
                "use a local '/assets/...' path."
            )
        norm = raw.replace("\\", "/")
        if ".." in norm.split("/"):
            raise ValueError(f"Path traversal ('..') is disallowed in texture path {raw!r}.")
        clean = norm.lstrip("/")
        if not clean.startswith(("assets/", "_pyfront/assets/")):
            clean = f"assets/{clean}"
        ext_ok = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg")
        if not clean.lower().endswith(ext_ok):
            raise ValueError(
                f"Unsupported image extension for {clean!r}; expected one of {ext_ok}"
            )
        return cls(f"/{clean}", **kwargs)

    @classmethod
    def from_bytes(
        cls,
        data: bytes | bytearray | memoryview,
        *,
        mime_type: str = "image/png",
        **kwargs: Any,
    ) -> Texture:
        """Create a texture directly from encoded image bytes (PNG/JPEG/WebP/SVG)."""
        allowed_mimes = ("image/png", "image/jpeg", "image/webp", "image/gif", "image/svg+xml")
        if mime_type not in allowed_mimes:
            raise ValueError(
                f"Unsupported texture MIME type {mime_type!r}; expected one of {allowed_mimes}"
            )
        raw = bytes(data)
        if not raw:
            raise ValueError("Texture byte payload cannot be empty.")
        b64 = base64.b64encode(raw).decode("ascii")
        return cls(f"data:{mime_type};base64,{b64}", **kwargs)

    @property
    def ref_count(self) -> int:
        return self._ref_count

    @property
    def disposed(self) -> bool:
        return self._disposed

    def _retain(self) -> None:
        self._ref_count += 1
        self._disposed = False

    def _release(self) -> bool:
        if self._ref_count > 0:
            self._ref_count -= 1
        return self._ref_count == 0

    def dispose(self, *, force: bool = False) -> bool:
        if self._disposed:
            return False
        if not force and self._ref_count > 0:
            return False
        self._disposed = True
        for view in list(self._owners):
            view._emit_op({"op": "dispose_texture", "texture_id": self.id})
        self._owners.clear()
        return True

    def to_spec(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "name": self.name,
            "source": self.source,
            "width": self.width,
            "height": self.height,
            "color_space": self.color_space,
            "wrap_s": self.wrap_s,
            "wrap_t": self.wrap_t,
            "min_filter": self.min_filter,
            "mag_filter": self.mag_filter,
            "repeat": list(self.repeat),
            "offset": list(self.offset),
            "rotation": self.rotation,
            "flip_y": self.flip_y,
            "anisotropy": self.anisotropy,
        }


Texture2D = Texture


class DataTexture(Texture):
    """In-memory RGBA `uint8` texture uploaded directly via transferable binary buffer."""

    kind = "data"

    def __init__(
        self,
        data: bytes | bytearray | memoryview,
        width: int,
        height: int,
        *,
        color_space: ColorSpace = "srgb",
        wrap_s: WrappingMode = "repeat",
        wrap_t: WrappingMode = "repeat",
        min_filter: FilterMode = "linear",
        mag_filter: Literal["linear", "nearest"] = "linear",
        repeat: tuple[float, float] = (1.0, 1.0),
        offset: tuple[float, float] = (0.0, 0.0),
        rotation: float = 0.0,
        flip_y: bool = False,
        anisotropy: int = 1,
        name: str = "",
        id: str | None = None,
    ) -> None:
        super().__init__(
            source=None,
            width=width,
            height=height,
            color_space=color_space,
            wrap_s=wrap_s,
            wrap_t=wrap_t,
            min_filter=min_filter,
            mag_filter=mag_filter,
            repeat=repeat,
            offset=offset,
            rotation=rotation,
            flip_y=flip_y,
            anisotropy=anisotropy,
            name=name,
            id=id,
        )
        raw = bytes(data)
        expected = int(width) * int(height) * 4
        if len(raw) != expected:
            raise ValueError(
                f"DataTexture RGBA buffer length {len(raw)} does not match "
                f"{width}x{height}x4={expected} bytes."
            )
        self._rgba_bytes = raw

    def to_bytes(self) -> bytes:
        return self._rgba_bytes

    def update_data(self, data: bytes | bytearray | memoryview) -> None:
        raw = bytes(data)
        assert self.width is not None and self.height is not None
        expected = self.width * self.height * 4
        if len(raw) != expected:
            raise ValueError(
                f"DataTexture RGBA buffer length {len(raw)} does not match {expected} bytes."
            )
        self._rgba_bytes = raw
        for view in list(self._owners):
            _TRANSPORT.notify_binary(
                "view3d",
                "upload_texture",
                [view._mounted_id or view.id, self.id, self.to_spec()],
                raw,
            )


def make_checker_texture(
    size: int = 8,
    *,
    color_a: tuple[int, int, int, int] = (240, 244, 248, 255),
    color_b: tuple[int, int, int, int] = (71, 85, 105, 255),
    color_space: ColorSpace = "srgb",
    repeat: tuple[float, float] = (4.0, 4.0),
    id: str | None = None,
) -> DataTexture:
    """Create a procedural RGBA checkerboard `DataTexture` without external network assets."""
    dim = max(2, int(size))
    buf = bytearray(dim * dim * 4)
    for y in range(dim):
        for x in range(dim):
            c = color_a if (x + y) % 2 == 0 else color_b
            idx = (y * dim + x) * 4
            buf[idx : idx + 4] = bytes(c)
    return DataTexture(
        buf,
        dim,
        dim,
        color_space=color_space,
        mag_filter="nearest",
        min_filter="nearest",
        repeat=repeat,
        id=id,
    )
