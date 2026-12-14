"""Modular Pyodide asset resolution, trusted fetch/verification, and bridge loading."""

from __future__ import annotations

import base64
import hashlib
import json
import mimetypes
import ntpath
import os
import shutil
import tarfile
import tempfile
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path, PurePosixPath
from typing import Any

PYODIDE_VERSION = "314.0.8"
PYODIDE_TARBALL_URL = "https://registry.npmjs.org/pyodide/-/pyodide-314.0.8.tgz"
PYODIDE_TARBALL_SHA512_B64 = (
    "74Wq1kXOC+CCEzAfxuRAO701nAcCMLjf8NrwvWpu8S41dVMXwXmLQ05dYB+F4e46AdnGo0oq7YHSVUpHsoarLQ=="
)

# Verified SHA-256 digests for pinned Pyodide 314.0.8 runtime files.
PYODIDE_FILE_SHA256: dict[str, str] = {
    "pyodide.mjs": "1bb8cc14f9405aaa7cd4e00c12edd0a8539de9cc026618d6ee5a9663f367dc70",
    "pyodide.asm.mjs": "22514b8be6980e28a02c8b1d6387ce8dfe666fc4edf8d547cff5dce29ff4d972",
    "pyodide.asm.wasm": "e14d49ceca9b4a0e274ea918f3a898de2d3880b6e5573a6cfe1a2267ecc70329",
    "python_stdlib.zip": "2bd3394a145bfbbe5bbc9d9d6ab9136abbb986c6fef6c142b3a2962227aa5c28",
    "pyodide-lock.json": "5dc2fc119108bc148c7457dc86e7675b5c87e1cafd420b9c34c1eaef7b36c010",
    "package.json": "cf0265c994f7de049944185538891e5d5c362ebef249e08b145ce64c3a562dd6",
}

_REQUIRED_PYODIDE_FILES = ("pyodide.mjs", "pyodide.asm.wasm", "python_stdlib.zip")

THREE_VERSION = "0.187.0"
THREE_LICENSE = "MIT"
THREE_TARBALL_URL = "https://registry.npmjs.org/three/-/three-0.187.0.tgz"
THREE_TARBALL_SHA512_B64 = (
    "Qiu7R+Cmh8CstZsY1uJOSWnVlfo7ZtNLV7mF8Jltk3LB3AtDu9cRZlcnRKkAk8Y4z6KKw35z7Y7Urd7jWY8etA=="
)
THREE_TARBALL_SHA256 = "ff540832ded0cfe919764d24a3d88f3e2a05f23303f876423e4f893841e90728"

# Verified SHA-256 digests for curated self-hosted Three.js 0.187.0 ESM runtime files.
THREE_FILE_SHA256: dict[str, str] = {
    "LICENSE": "8b378ebe60e2fe500158cb0ac71cb5e8b7d92953c2abcc63a0eb90499653b5bc",
    "package.json": "87f2c99a8718e5fdd6f5e51427fde52c6075f2f698ddf8f7b4e162882df93940",
    "build/three.module.js": "104f56145899722094556490d787aae0617cc2fc3382f31df02d724ea1aee341",
    "build/three.core.js": "613e370f76638fdef83926642bf256dc9615684922de1ce1f63a8583e5d78578",
    "examples/jsm/controls/OrbitControls.js": (
        "e7fca2fe9e7670a828af9b28084669a5909445b7f36f1f26cee9bf8f2961c32c"
    ),
    "examples/jsm/controls/TransformControls.js": (
        "151befe25bb0d68626f9a6b033625b7b0cf6848e39ba71623b7bed8e3df565d6"
    ),
    "examples/jsm/loaders/GLTFLoader.js": (
        "532ac726e120039acbcd6cf54328c57acbf7b438176afaa6951257126d11bff1"
    ),
    "examples/jsm/utils/BufferGeometryUtils.js": (
        "7bda2a8ba836b2bcf67cb938d4b9e1bb5d1b1bc616817103ed858c0b58296ce7"
    ),
    "examples/jsm/utils/SkeletonUtils.js": (
        "b1632a703206c3d830de9fcbe515696770d04b71a15ee6b50afa6d2c3298c86f"
    ),
}

_REQUIRED_THREE_FILES = ("build/three.module.js", "build/three.core.js")


def default_user_cache_dir() -> Path:
    """Return per-user OS-appropriate PyFront Pyodide cache directory."""
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        return base / "pyfront" / "runtime" / "pyodide" / PYODIDE_VERSION
    xdg = os.environ.get("XDG_CACHE_HOME")
    base = Path(xdg) if xdg else (Path.home() / ".cache")
    return base / "pyfront" / "runtime" / "pyodide" / PYODIDE_VERSION


def _has_pyodide_files(candidate: Path) -> bool:
    return candidate.is_dir() and all((candidate / f).is_file() for f in _REQUIRED_PYODIDE_FILES)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(65536):
            h.update(chunk)
    return h.hexdigest()


def verify_pyodide_runtime(runtime_dir: Path) -> tuple[bool, list[str]]:
    """Verify all pinned Pyodide 314.0.8 runtime files against trusted SHA-256 digests."""
    errors: list[str] = []
    if not runtime_dir.is_dir():
        return False, [f"Directory does not exist: {runtime_dir}"]
    for fname, expected_sha in PYODIDE_FILE_SHA256.items():
        fpath = runtime_dir / fname
        if not fpath.is_file():
            errors.append(f"Missing runtime file: {fname}")
            continue
        actual = _sha256_file(fpath)
        if actual != expected_sha:
            errors.append(f"Hash mismatch for {fname}: expected {expected_sha}, got {actual}")
    return len(errors) == 0, errors


_WIN_RESERVED_NAMES = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)


def _safe_tar_extract_target(
    extract_dir: Path,
    member_name: str,
    *,
    strip_package_prefix: bool = True,
) -> tuple[str, Path] | None:
    """Validate a POSIX tar entry and resolve its destination inside extract_dir."""
    if not member_name or "\x00" in member_name or "\\" in member_name or ":" in member_name:
        raise RuntimeError(f"Unsafe tar entry rejected: {member_name!r}")
    drive, _ = ntpath.splitdrive(member_name)
    if drive or member_name.startswith("/"):
        raise RuntimeError(f"Unsafe tar entry rejected: {member_name!r}")

    posix_rel = PurePosixPath(member_name)
    if posix_rel.is_absolute() or ".." in posix_rel.parts:
        raise RuntimeError(f"Unsafe tar entry rejected: {member_name!r}")

    parts = [p for p in posix_rel.parts if p not in ("", ".")]
    if strip_package_prefix and parts and parts[0] == "package":
        parts = parts[1:]
    if not parts:
        return None

    for part in parts:
        if part.endswith((" ", ".")) or part.split(".", 1)[0].upper() in _WIN_RESERVED_NAMES:
            raise RuntimeError(f"Unsafe tar entry rejected: {member_name!r}")

    # Resolve root and target symmetrically so Windows 8.3 short paths (e.g. RUNNER~1) match.
    extract_root = extract_dir.resolve()
    dest_file = (extract_root / Path(*parts)).resolve()
    if not dest_file.is_relative_to(extract_root):
        raise RuntimeError(f"Tar path traversal rejected: {member_name!r}")
    return "/".join(parts), dest_file


def fetch_pyodide_runtime(
    *,
    dest: Path | None = None,
    source_url: str = PYODIDE_TARBALL_URL,
    from_archive: Path | None = None,
    force: bool = False,
    verify_tarball_sha512: bool = True,
    progress_cb: Callable[[str], None] | None = None,
) -> Path:
    """Download/extract pinned Pyodide 314.0.8 runtime and verify trusted SHA-256 hashes."""
    target_dir = (dest or default_user_cache_dir()).resolve()
    log = progress_cb or (lambda _msg: None)

    if not force:
        ok, _ = verify_pyodide_runtime(target_dir)
        if ok:
            log(f"Pyodide {PYODIDE_VERSION} already cached and verified at {target_dir}")
            return target_dir

    with tempfile.TemporaryDirectory() as tmp_str:
        tmp_dir = Path(tmp_str)
        archive_path = tmp_dir / f"pyodide-{PYODIDE_VERSION}.tgz"

        if from_archive is not None:
            src_archive = Path(from_archive).resolve()
            if not src_archive.is_file():
                raise FileNotFoundError(f"Offline archive not found: {src_archive}")
            log(f"Using local archive {src_archive}")
            shutil.copyfile(src_archive, archive_path)
        else:
            log(f"Downloading Pyodide {PYODIDE_VERSION} from {source_url}...")
            req = urllib.request.Request(
                source_url,
                headers={"User-Agent": f"PyFront/{PYODIDE_VERSION}"},
            )
            with urllib.request.urlopen(req, timeout=120) as resp, archive_path.open("wb") as out:
                total = int(resp.headers.get("Content-Length") or 0)
                downloaded = 0
                last_pct = -1
                while chunk := resp.read(131072):
                    out.write(chunk)
                    downloaded += len(chunk)
                    if total > 0:
                        pct = int((downloaded * 100) / total)
                        if pct >= last_pct + 20:
                            last_pct = pct
                            log(f"  downloaded {pct}% ({downloaded // 1024} / {total // 1024} kB)")

        if verify_tarball_sha512 and from_archive is None and source_url == PYODIDE_TARBALL_URL:
            h512 = hashlib.sha512()
            with archive_path.open("rb") as fh:
                while chunk := fh.read(131072):
                    h512.update(chunk)
            actual_b64 = base64.b64encode(h512.digest()).decode("ascii")
            if actual_b64 != PYODIDE_TARBALL_SHA512_B64:
                raise RuntimeError(
                    "Downloaded Pyodide tarball failed SHA-512 integrity check! "
                    f"Expected {PYODIDE_TARBALL_SHA512_B64}, got {actual_b64}"
                )
            log("Tarball SHA-512 integrity verified.")

        extract_dir = (tmp_dir / "extracted").resolve()
        extract_dir.mkdir(parents=True, exist_ok=True)
        with tarfile.open(archive_path, "r:gz") as tf:
            for member in tf.getmembers():
                if not member.isfile():
                    continue
                resolved_target = _safe_tar_extract_target(extract_dir, member.name)
                if resolved_target is None:
                    continue
                _, dest_file = resolved_target
                dest_file.parent.mkdir(parents=True, exist_ok=True)
                src_f = tf.extractfile(member)
                if src_f is not None:
                    with src_f, dest_file.open("wb") as dst_f:
                        shutil.copyfileobj(src_f, dst_f)

        ok, errs = verify_pyodide_runtime(extract_dir)
        if not ok:
            raise RuntimeError("Extracted Pyodide failed SHA-256 verification: " + "; ".join(errs))

        target_dir.mkdir(parents=True, exist_ok=True)
        for item in extract_dir.iterdir():
            dst = target_dir / item.name
            if item.is_file():
                shutil.copy2(item, dst)

        manifest = {
            "pyodide_version": PYODIDE_VERSION,
            "source": str(from_archive) if from_archive else source_url,
            "fetched_at_utc": datetime.now(UTC).isoformat(),
            "files": PYODIDE_FILE_SHA256,
        }
        (target_dir / ".pyfront-runtime.json").write_text(
            json.dumps(manifest, indent=2), encoding="utf-8"
        )
        log(f"Pyodide {PYODIDE_VERSION} verified and ready at {target_dir}")
        return target_dir


def resolve_pyodide_dir(explicit_dir: str | Path | None = None) -> Path | None:
    """Locate self-hosted Pyodide 314.0.8 assets without bundling 13 MB into the core wheel."""
    candidates: list[Path] = []
    if explicit_dir is not None:
        candidates.append(Path(explicit_dir))

    env_dir = os.environ.get("PYFRONT_PYODIDE_DIR")
    if env_dir:
        candidates.append(Path(env_dir))

    cwd = Path.cwd()
    candidates.append(cwd / ".pyfront" / "runtime" / "pyodide" / PYODIDE_VERSION)
    candidates.append(default_user_cache_dir())
    candidates.append(cwd / "experiments" / "browser-python" / "node_modules" / "pyodide")

    pkg_root = Path(__file__).resolve().parents[4]
    candidates.append(pkg_root / "experiments" / "browser-python" / "node_modules" / "pyodide")

    for candidate in candidates:
        resolved = candidate.resolve()
        if _has_pyodide_files(resolved):
            return resolved
    return None


def get_bridge_asset(name: str) -> tuple[bytes, str] | None:
    """Safely read an internal JS/CSS bridge file from pyfront.browser_runtime.bridge."""
    clean = name.strip("/")
    if not clean or "/" in clean or "\\" in clean or ".." in clean:
        return None
    try:
        target = resources.files("pyfront.browser_runtime").joinpath("bridge", clean)
        if not target.is_file():
            return None
        data = target.read_bytes()
    except (FileNotFoundError, ModuleNotFoundError, OSError):
        return None

    if clean.endswith(".js") or clean.endswith(".mjs"):
        return data, "application/javascript; charset=utf-8"
    if clean.endswith(".css"):
        return data, "text/css; charset=utf-8"
    mime, _ = mimetypes.guess_type(clean)
    return data, mime or "application/octet-stream"


def _walk_client_traversable(node: Any, prefix: str, out: dict[str, str]) -> None:
    for entry in node.iterdir():
        if entry.name == "__pycache__":
            continue
        rel = f"{prefix}/{entry.name}" if prefix else entry.name
        if entry.is_dir():
            _walk_client_traversable(entry, rel, out)
        elif entry.name.endswith(".py") and entry.is_file():
            out[f"pyfront/{rel}"] = entry.read_text(encoding="utf-8")


def default_three_cache_dir() -> Path:
    """Return per-user OS-appropriate PyFront Three.js cache directory."""
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        return base / "pyfront" / "runtime" / "three" / THREE_VERSION
    xdg = os.environ.get("XDG_CACHE_HOME")
    base = Path(xdg) if xdg else (Path.home() / ".cache")
    return base / "pyfront" / "runtime" / "three" / THREE_VERSION


def _has_three_files(candidate: Path) -> bool:
    return candidate.is_dir() and all((candidate / f).is_file() for f in _REQUIRED_THREE_FILES)


def verify_three_runtime(runtime_dir: Path) -> tuple[bool, list[str]]:
    """Verify all curated Three.js 0.187.0 runtime files against trusted SHA-256 digests."""
    errors: list[str] = []
    if not runtime_dir.is_dir():
        return False, [f"Directory does not exist: {runtime_dir}"]
    for rel_path, expected_sha in THREE_FILE_SHA256.items():
        fpath = runtime_dir / rel_path
        if not fpath.is_file():
            errors.append(f"Missing Three.js file: {rel_path}")
            continue
        actual = _sha256_file(fpath)
        if actual != expected_sha:
            errors.append(f"Hash mismatch for {rel_path}: expected {expected_sha}, got {actual}")
    return len(errors) == 0, errors


def fetch_three_runtime(
    *,
    dest: Path | None = None,
    source_url: str = THREE_TARBALL_URL,
    from_archive: Path | None = None,
    force: bool = False,
    verify_tarball_sha512: bool = True,
    progress_cb: Callable[[str], None] | None = None,
) -> Path:
    """Download/extract pinned Three.js 0.187.0 runtime assets and verify integrity hashes."""
    target_dir = (dest or default_three_cache_dir()).resolve()
    log = progress_cb or (lambda _msg: None)

    if not force:
        ok, _ = verify_three_runtime(target_dir)
        if ok:
            log(f"Verified Three.js {THREE_VERSION} already present at {target_dir}")
            return target_dir

    with tempfile.TemporaryDirectory(prefix="pyfront-three-") as tmp:
        tmp_dir = Path(tmp)
        archive_path = tmp_dir / f"three-{THREE_VERSION}.tgz"
        if from_archive is not None:
            src_arc = Path(from_archive).resolve()
            if not src_arc.is_file():
                raise FileNotFoundError(f"Three.js archive not found: {src_arc}")
            shutil.copy2(src_arc, archive_path)
            log(f"Loaded local archive {src_arc}")
        else:
            log(f"Downloading Three.js {THREE_VERSION} from {source_url} ...")
            req = urllib.request.Request(source_url, headers={"User-Agent": "pyfront-cli/0.1"})
            with urllib.request.urlopen(req, timeout=120) as resp, archive_path.open("wb") as out_f:
                shutil.copyfileobj(resp, out_f)

        raw_bytes = archive_path.read_bytes()
        if verify_tarball_sha512:
            digest_b64 = base64.b64encode(hashlib.sha512(raw_bytes).digest()).decode("ascii")
            if digest_b64 != THREE_TARBALL_SHA512_B64:
                raise RuntimeError(
                    "Three.js archive SHA-512 integrity check failed! "
                    f"Expected {THREE_TARBALL_SHA512_B64}, got {digest_b64}."
                )
            log("Three.js tarball SHA-512 integrity verified.")

        extract_dir = (tmp_dir / "extracted").resolve()
        extract_dir.mkdir(parents=True, exist_ok=True)
        wanted = set(THREE_FILE_SHA256)
        with tarfile.open(archive_path, "r:gz") as tf:
            for member in tf.getmembers():
                if not member.isfile():
                    continue
                resolved_target = _safe_tar_extract_target(extract_dir, member.name)
                if resolved_target is None:
                    continue
                rel_posix, dest_file = resolved_target
                if rel_posix not in wanted:
                    continue
                dest_file.parent.mkdir(parents=True, exist_ok=True)
                src_f = tf.extractfile(member)
                if src_f is not None:
                    with src_f, dest_file.open("wb") as dst_f:
                        shutil.copyfileobj(src_f, dst_f)

        ok, errs = verify_three_runtime(extract_dir)
        if not ok:
            raise RuntimeError("Extracted Three.js failed SHA-256 verification: " + "; ".join(errs))

        target_dir.mkdir(parents=True, exist_ok=True)
        for rel_posix in THREE_FILE_SHA256:
            dst = target_dir / rel_posix
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(extract_dir / rel_posix, dst)

        manifest = {
            "package": "three",
            "version": THREE_VERSION,
            "license": THREE_LICENSE,
            "source": str(from_archive) if from_archive else source_url,
            "tarball_sha512": f"sha512-{THREE_TARBALL_SHA512_B64}",
            "tarball_sha256": hashlib.sha256(raw_bytes).hexdigest(),
            "fetched_at_utc": datetime.now(UTC).isoformat(),
            "files": THREE_FILE_SHA256,
        }
        (target_dir / ".pyfront-three-runtime.json").write_text(
            json.dumps(manifest, indent=2), encoding="utf-8"
        )
        log(f"Three.js {THREE_VERSION} verified and ready at {target_dir}")
        return target_dir


def resolve_three_dir(explicit_dir: str | Path | None = None) -> Path | None:
    """Locate self-hosted Three.js 0.187.0 assets without bundling into core PyFront wheel."""
    candidates: list[Path] = []
    if explicit_dir is not None:
        candidates.append(Path(explicit_dir))

    env_dir = os.environ.get("PYFRONT_THREE_DIR")
    if env_dir:
        candidates.append(Path(env_dir))

    cwd = Path.cwd()
    candidates.append(cwd / ".pyfront" / "runtime" / "three" / THREE_VERSION)
    candidates.append(default_three_cache_dir())

    pkg_root = Path(__file__).resolve().parents[4]
    candidates.append(pkg_root / ".pyfront" / "runtime" / "three" / THREE_VERSION)

    for candidate in candidates:
        resolved = candidate.resolve()
        if _has_three_files(resolved):
            return resolved
    return None


def collect_runtime_client_package() -> dict[str, str]:
    """Read pure-Python browser client runtime modules for mounting inside Pyodide MEMFS."""
    client_dir = resources.files("pyfront.browser_runtime").joinpath("client")
    out: dict[str, str] = {}
    _walk_client_traversable(client_dir, "", out)
    return out


def runtime_bundle_hash(runtime_files: dict[str, str]) -> str:
    """Deterministic digest over Pyodide version + internal PyFront client runtime sources."""
    h = hashlib.sha256()
    h.update(PYODIDE_VERSION.encode("utf-8"))
    for key in sorted(runtime_files):
        h.update(key.encode("utf-8"))
        h.update(runtime_files[key].encode("utf-8"))
    return h.hexdigest()[:16]
