"""Python-Owned 3D GLTF/GLB Model Asset Loader & Deterministic Binary Builder (Phase H4.5)."""

from __future__ import annotations

import json
import struct
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any

from ..browser import _TRANSPORT
from ..reactive import State
from .core import Object3D

if TYPE_CHECKING:
    from .core import View3D

_ALLOWED_GLTF_EXTS = (".glb", ".gltf")


def validate_gltf_source(source: str) -> str:
    """Validate and normalize a self-hosted GLTF/GLB path or URI (blocks remote CDNs)."""
    raw = str(source or "").strip()
    if not raw:
        raise ValueError("GLTF/GLB source cannot be empty.")
    low = raw.lower()
    if low.startswith(("http://", "https://", "javascript:", "vbscript:", "file://")):
        raise ValueError(
            f"External or unsafe GLTF URI {raw!r} is disallowed; "
            "use a project '/assets/...' path or Model3D.from_bytes(...)."
        )
    if low.startswith(("data:", "blob:")):
        return raw

    norm = raw.replace("\\", "/")
    if ".." in norm.split("/"):
        raise ValueError(f"Path traversal ('..') is disallowed in asset path {raw!r}.")
    clean = norm.lstrip("/")
    if not clean.startswith(("assets/", "_pyfront/assets/")):
        clean = f"assets/{clean}"
    clean_path = f"/{clean}"
    if not clean_path.lower().endswith(_ALLOWED_GLTF_EXTS):
        raise ValueError(
            f"Unsupported 3D model extension for {clean_path!r}; expected .glb or .gltf."
        )
    return clean_path


def make_minimal_glb(
    positions: Sequence[float] | None = None,
    indices: Sequence[int] | None = None,
    *,
    base_color_rgba: tuple[float, float, float, float] = (0.486, 0.361, 0.988, 1.0),
    metallic: float = 0.25,
    roughness: float = 0.45,
    name: str = "PyFrontGLTFMesh",
) -> bytes:
    """Build a valid glTF 2.0 binary (`.glb`) asset purely in Python (no external tools)."""
    if positions is None:
        # Crisp pyramid / tetrahedron-like prism mesh with non-degenerate bounding volume
        pts = [
            -0.6, -0.5,  0.6,
             0.6, -0.5,  0.6,
             0.6, -0.5, -0.6,
            -0.6, -0.5, -0.6,
             0.0,  0.7,  0.0,
        ]
    else:
        pts = [float(v) for v in positions]
    if len(pts) < 9 or len(pts) % 3 != 0:
        raise ValueError("GLB positions must have >= 3 XYZ vertices (multiple of 3).")

    if indices is None:
        idx = [
            0, 1, 2, 0, 2, 3,
            0, 1, 4,
            1, 2, 4,
            2, 3, 4,
            3, 0, 4,
        ]
    else:
        idx = [int(i) for i in indices]

    xs = pts[0::3]
    ys = pts[1::3]
    zs = pts[2::3]
    pos_bytes = struct.pack(f"<{len(pts)}f", *pts)
    idx_bytes = struct.pack(f"<{len(idx)}H", *idx)
    while len(idx_bytes) % 4 != 0:
        idx_bytes += b"\x00"
    bin_chunk = pos_bytes + idx_bytes

    gltf: dict[str, Any] = {
        "asset": {"version": "2.0", "generator": "PyFront GLB Builder"},
        "scene": 0,
        "scenes": [{"name": "DefaultScene", "nodes": [0]}],
        "nodes": [{"name": name, "mesh": 0}],
        "meshes": [
            {
                "name": name,
                "primitives": [{"attributes": {"POSITION": 0}, "indices": 1, "material": 0}],
            }
        ],
        "materials": [
            {
                "name": f"{name}Material",
                "pbrMetallicRoughness": {
                    "baseColorFactor": [float(c) for c in base_color_rgba],
                    "metallicFactor": float(metallic),
                    "roughnessFactor": float(roughness),
                },
            }
        ],
        "buffers": [{"byteLength": len(bin_chunk)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": len(pos_bytes), "target": 34962},
            {
                "buffer": 0,
                "byteOffset": len(pos_bytes),
                "byteLength": len(idx) * 2,
                "target": 34963,
            },
        ],
        "accessors": [
            {
                "bufferView": 0,
                "componentType": 5126,
                "count": len(pts) // 3,
                "type": "VEC3",
                "min": [min(xs), min(ys), min(zs)],
                "max": [max(xs), max(ys), max(zs)],
            },
            {
                "bufferView": 1,
                "componentType": 5123,
                "count": len(idx),
                "type": "SCALAR",
            },
        ],
    }

    json_bytes = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    while len(json_bytes) % 4 != 0:
        json_bytes += b" "

    total_len = 12 + 8 + len(json_bytes) + 8 + len(bin_chunk)
    header = struct.pack("<III", 0x46546C67, 2, total_len)
    chunk0 = struct.pack("<II", len(json_bytes), 0x4E4F534A) + json_bytes
    chunk1 = struct.pack("<II", len(bin_chunk), 0x004E4942) + bin_chunk
    return header + chunk0 + chunk1


class Model3D(Object3D):
    """Scene-graph node loading a glTF 2.0 / `.glb` asset through PyFront's Three.js bridge."""

    kind = "gltf_model"

    def __init__(
        self,
        source: str | None = None,
        *,
        data: bytes | bytearray | memoryview | None = None,
        position: Any = (0.0, 0.0, 0.0),
        rotation: Any = (0.0, 0.0, 0.0),
        quaternion: Any = None,
        scale: Any = (1.0, 1.0, 1.0),
        visible: Any = True,
        cast_shadow: Any = False,
        receive_shadow: Any = False,
        pickable: bool = True,
        name: str = "",
        metadata: dict[str, Any] | None = None,
        id: str | None = None,
        on_load: Callable[[dict[str, Any]], Any] | None = None,
        on_error: Callable[[dict[str, Any]], Any] | None = None,
        on_click: Callable[..., Any] | None = None,
        on_pointer_enter: Callable[..., Any] | None = None,
        on_pointer_leave: Callable[..., Any] | None = None,
    ) -> None:
        if source is None and data is None:
            raise ValueError("Model3D requires either source=... or data=... GLB bytes.")
        super().__init__(
            position=position,
            rotation=rotation,
            quaternion=quaternion,
            scale=scale,
            visible=visible,
            cast_shadow=cast_shadow,
            receive_shadow=receive_shadow,
            pickable=pickable,
            name=name,
            metadata=metadata,
            id=id,
            on_click=on_click,
            on_pointer_enter=on_pointer_enter,
            on_pointer_leave=on_pointer_leave,
        )
        self.source: str | None = validate_gltf_source(source) if source is not None else None
        self._glb_bytes: bytes | None = bytes(data) if data is not None else None
        self.on_load = on_load
        self.on_error = on_error
        self.load_status: State[str] = State("loading")
        self.error_message: State[str | None] = State(None)
        self.animations: State[tuple[str, ...]] = State(())
        self.mesh_count: State[int] = State(0)
        self.node_names: State[tuple[str, ...]] = State(())
        self._active_clip: str | int | None = None
        self._clip_loop: bool = True
        self._clip_speed: float = 1.0

    @classmethod
    def from_bytes(cls, data: bytes | bytearray | memoryview, **kwargs: Any) -> Model3D:
        """Load a binary `.glb` asset directly from an in-memory buffer."""
        raw = bytes(data)
        if len(raw) < 12 or raw[:4] != b"glTF":
            raise ValueError("Invalid GLB binary header (expected 'glTF' magic bytes).")
        return cls(data=raw, **kwargs)

    @classmethod
    def from_file(cls, path: str, **kwargs: Any) -> Model3D:
        """Load a `.glb` or `.gltf` file located under the project's `/assets/` directory."""
        return cls(source=path, **kwargs)

    def play_animation(
        self, clip: str | int = 0, *, loop: bool = True, speed: float = 1.0
    ) -> None:
        """Play an embedded GLTF animation clip inside browser rAF with zero Worker IPC."""
        self._active_clip = clip
        self._clip_loop = bool(loop)
        self._clip_speed = float(speed)
        self._emit_to_views(
            {
                "op": "model_play_animation",
                "object_id": self.id,
                "clip": clip,
                "loop": self._clip_loop,
                "speed": self._clip_speed,
            }
        )

    def stop_animation(self) -> None:
        self._active_clip = None
        self._emit_to_views({"op": "model_stop_animation", "object_id": self.id})

    def _handle_loader_event(self, payload: dict[str, Any]) -> None:
        ev = str(payload.get("name", ""))
        if ev == "model_loaded":
            self.load_status.set("loaded")
            self.error_message.set(None)
            self.animations.set(tuple(str(a) for a in payload.get("animations", ())))
            self.mesh_count.set(int(payload.get("mesh_count", 0)))
            self.node_names.set(tuple(str(n) for n in payload.get("node_names", ())))
            if self.on_load is not None:
                self.on_load(payload)
        elif ev == "model_error":
            self.load_status.set("error")
            self.error_message.set(str(payload.get("message", "Failed to load GLTF model.")))
            if self.on_error is not None:
                self.on_error(payload)

    def _bind_extra_reactive(self, view: View3D, scope: Any) -> None:
        if self._glb_bytes is not None:
            vid = view._mounted_id or view.id
            view._binary_uploads_sent += 1
            _TRANSPORT.notify_binary("view3d", "upload_gltf", [vid, self.id], self._glb_bytes)

    def to_spec(self) -> dict[str, Any]:
        spec = super().to_spec()
        spec["source"] = self.source
        spec["has_binary"] = self._glb_bytes is not None
        if self._active_clip is not None:
            spec["active_clip"] = self._active_clip
            spec["clip_loop"] = self._clip_loop
            spec["clip_speed"] = self._clip_speed
        return spec


def load_gltf(source: str, **kwargs: Any) -> Model3D:
    """Convenience constructor returning a `Model3D` for a local `.glb`/`.gltf` asset."""
    return Model3D.from_file(source, **kwargs)


__all__ = ["Model3D", "load_gltf", "make_minimal_glb", "validate_gltf_source"]
