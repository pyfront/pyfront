"""Modular Pyodide asset resolution, trusted fetch/verification, and bridge loading."""

from __future__ import annotations

import base64
import errno
import hashlib
import http.client
import json
import mimetypes
import ntpath
import os
import shutil
import tarfile
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path, PurePosixPath
from typing import Any, Literal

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


MANIFEST_SCHEMA_VERSION = 1
PYODIDE_MANIFEST_FILENAME = ".pyfront-runtime.json"
THREE_MANIFEST_FILENAME = ".pyfront-three-runtime.json"


@dataclass(frozen=True, slots=True)
class RuntimeCacheCheck:
    """Outcome of runtime cache validation, distinguishing fast vs cryptographic checks.

    Note: `fast_cache_check` inspects file existence, sizes, modification timestamps, and
    manifest schema/metadata only. It is NOT cryptographic proof of integrity; explicit
    verification or any detected discrepancy falls back to full SHA-256 verification.
    """

    valid: bool
    method: Literal["fast_cache_check", "sha256", "none"]
    errors: tuple[str, ...] = ()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(65536):
            h.update(chunk)
    return h.hexdigest()


def _is_retryable_replace_oserror(exc: OSError) -> bool:
    if isinstance(exc, PermissionError):
        return True
    winerr = getattr(exc, "winerror", None)
    if winerr in (5, 32, 33, 145):
        return True
    return exc.errno in (errno.EACCES, errno.EBUSY, errno.ENOTEMPTY, errno.EEXIST)


def _replace_file_with_retry(
    src: Path,
    dst: Path,
    *,
    max_retries: int = 6,
    initial_delay: float = 0.05,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> None:
    """Atomically move/replace `src` onto `dst` with bounded Windows NTFS backoff."""
    delay = max(0.005, float(initial_delay))
    last_exc: OSError | None = None
    for attempt in range(max(1, max_retries)):
        try:
            os.replace(src, dst)
            return
        except OSError as exc:
            last_exc = exc
            if not _is_retryable_replace_oserror(exc) or attempt + 1 >= max(1, max_retries):
                break
            sleep_fn(min(1.0, delay))
            delay *= 2.0
    assert last_exc is not None
    hint = (
        " Another process or Windows antivirus scanner may hold an open file handle."
        if os.name == "nt"
        else ""
    )
    raise OSError(
        last_exc.errno,
        f"Failed atomic replacement {src} -> {dst} after {max_retries} attempt(s): "
        f"{last_exc}.{hint}",
    ) from last_exc


def _atomic_replace_directory(
    staging_dir: Path,
    target_dir: Path,
    *,
    resource_name: str,
    max_retries: int = 6,
    initial_delay: float = 0.05,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> None:
    """Install `staging_dir` at `target_dir` using same-filesystem atomic renames with rollback."""
    target_dir.parent.mkdir(parents=True, exist_ok=True)
    if not target_dir.exists():
        try:
            _replace_file_with_retry(
                staging_dir,
                target_dir,
                max_retries=max_retries,
                initial_delay=initial_delay,
                sleep_fn=sleep_fn,
            )
            return
        except OSError as exc:
            raise RuntimeError(
                f"Failed during atomic install stage of {resource_name} at {target_dir}: {exc}"
            ) from exc

    backup_dir = (
        target_dir.parent
        / f".pyfront-backup-{target_dir.name}-{os.getpid()}-{uuid.uuid4().hex[:8]}"
    )
    try:
        _replace_file_with_retry(
            target_dir,
            backup_dir,
            max_retries=max_retries,
            initial_delay=initial_delay,
            sleep_fn=sleep_fn,
        )
    except OSError as exc:
        raise RuntimeError(
            f"Failed moving existing {resource_name} cache out of the way at {target_dir}; "
            f"existing cache preserved. Cause: {exc}"
        ) from exc

    try:
        _replace_file_with_retry(
            staging_dir,
            target_dir,
            max_retries=max_retries,
            initial_delay=initial_delay,
            sleep_fn=sleep_fn,
        )
    except OSError as exc:
        rollback_note = ""
        try:
            _replace_file_with_retry(
                backup_dir,
                target_dir,
                max_retries=max_retries,
                initial_delay=initial_delay,
                sleep_fn=sleep_fn,
            )
        except OSError as rb_exc:
            rollback_note = f" Rollback also failed ({rb_exc}); backup remains at {backup_dir}."
        else:
            rollback_note = " Previous valid cache was restored."
        raise RuntimeError(
            f"Failed installing staged {resource_name} at {target_dir}: {exc}.{rollback_note}"
        ) from exc

    shutil.rmtree(backup_dir, ignore_errors=True)


def _cleanup_abandoned_runtime_dirs(parent_dir: Path, target_name: str) -> None:
    if not parent_dir.is_dir():
        return
    staging_prefix = f".pyfront-staging-{target_name}-"
    backup_prefix = f".pyfront-backup-{target_name}-"
    has_target = (parent_dir / target_name).exists()
    for entry in parent_dir.iterdir():
        if not entry.is_dir():
            continue
        if entry.name.startswith(staging_prefix) or (
            has_target and entry.name.startswith(backup_prefix)
        ):
            shutil.rmtree(entry, ignore_errors=True)


def _is_permanent_http_error(exc: urllib.error.HTTPError) -> bool:
    return 400 <= exc.code < 500 and exc.code not in (408, 429)


def download_file_with_retries(
    url: str,
    dest_path: Path,
    *,
    resource_name: str,
    timeout: float = 30.0,
    max_attempts: int = 3,
    initial_backoff: float = 0.5,
    max_backoff: float = 8.0,
    headers: dict[str, str] | None = None,
    progress_cb: Callable[[str], None] | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> int:
    """Download `url` to `dest_path` with explicit timeout, bounded retries, and cleanup."""
    attempts = max(1, int(max_attempts))
    log = progress_cb or (lambda _msg: None)
    req_headers = headers or {"User-Agent": f"PyFront/{PYODIDE_VERSION}"}
    last_exc: Exception | None = None

    for attempt in range(1, attempts + 1):
        dest_path.unlink(missing_ok=True)
        try:
            req = urllib.request.Request(url, headers=req_headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
                resp_headers = getattr(resp, "headers", None)
                raw_len = resp_headers.get("Content-Length") if resp_headers is not None else None
                try:
                    expected_len = int(raw_len) if raw_len is not None else 0
                except (TypeError, ValueError):
                    expected_len = 0

                downloaded = 0
                last_pct = -1
                with dest_path.open("wb") as out:
                    while chunk := resp.read(131072):
                        out.write(chunk)
                        downloaded += len(chunk)
                        if expected_len > 0:
                            pct = int((downloaded * 100) / expected_len)
                            if pct >= last_pct + 20:
                                last_pct = pct
                                log(
                                    f"  downloaded {pct}% "
                                    f"({downloaded // 1024} / {expected_len // 1024} kB)"
                                )
                    out.flush()

                if expected_len > 0 and downloaded != expected_len:
                    raise OSError(
                        f"Incomplete download for {resource_name}: "
                        f"received {downloaded} of {expected_len} expected bytes."
                    )
                return downloaded
        except urllib.error.HTTPError as exc:
            dest_path.unlink(missing_ok=True)
            if _is_permanent_http_error(exc):
                raise RuntimeError(
                    f"Download failed for {resource_name} at stage 'download' ({url}): "
                    f"permanent HTTP {exc.code} ({exc.reason})."
                ) from exc
            last_exc = exc
        except (
            urllib.error.URLError,
            http.client.IncompleteRead,
            TimeoutError,
            OSError,
        ) as exc:
            dest_path.unlink(missing_ok=True)
            last_exc = exc
        except BaseException:
            dest_path.unlink(missing_ok=True)
            raise

        if attempt < attempts:
            wait = min(max_backoff, max(0.0, initial_backoff) * (2 ** (attempt - 1)))
            log(
                f"Download attempt {attempt}/{attempts} failed for {resource_name} ({last_exc}); "
                f"retrying in {wait:.2f}s..."
            )
            sleep_fn(wait)

    raise RuntimeError(
        f"Download failed for {resource_name} at stage 'download' ({url}) "
        f"after {attempts} attempt(s): {last_exc}"
    ) from last_exc


def _collect_file_stats(
    root_dir: Path, expected_hashes: dict[str, str]
) -> dict[str, dict[str, Any]]:
    stats: dict[str, dict[str, Any]] = {}
    for rel_path, expected_sha in expected_hashes.items():
        st = (root_dir / rel_path).stat()
        stats[rel_path] = {
            "size": st.st_size,
            "mtime_ns": st.st_mtime_ns,
            "sha256": expected_sha,
        }
    return stats


def _fast_check_manifest(
    runtime_dir: Path,
    *,
    manifest_filename: str,
    version_key: str,
    expected_version: str,
    expected_hashes: dict[str, str],
) -> bool:
    """Fast non-cryptographic cache check via manifest schema + size/mtime_ns inspection."""
    if not runtime_dir.is_dir():
        return False
    manifest_path = runtime_dir / manifest_filename
    if not manifest_path.is_file():
        return False
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError):
        return False
    if not isinstance(data, dict):
        return False
    if data.get("manifest_version") != MANIFEST_SCHEMA_VERSION:
        return False
    if data.get(version_key) != expected_version:
        return False
    if data.get("files") != expected_hashes:
        return False
    file_stats = data.get("file_stats")
    if not isinstance(file_stats, dict):
        return False
    for rel_path, expected_sha in expected_hashes.items():
        entry = file_stats.get(rel_path)
        if not isinstance(entry, dict):
            return False
        if entry.get("sha256") != expected_sha:
            return False
        expected_size = entry.get("size")
        expected_mtime_ns = entry.get("mtime_ns")
        if (
            not isinstance(expected_size, int)
            or isinstance(expected_size, bool)
            or not isinstance(expected_mtime_ns, int)
            or isinstance(expected_mtime_ns, bool)
        ):
            return False
        fpath = runtime_dir / rel_path
        try:
            st = fpath.stat()
        except OSError:
            return False
        if st.st_size != expected_size or st.st_mtime_ns != expected_mtime_ns:
            return False
    return True


def check_pyodide_cache(
    runtime_dir: Path,
    *,
    full_verify: bool = False,
) -> RuntimeCacheCheck:
    """Inspect Pyodide runtime cache; falls back to full SHA-256 on any fast-check discrepancy."""
    if not runtime_dir.is_dir():
        return RuntimeCacheCheck(
            valid=False,
            method="none",
            errors=(f"Directory does not exist: {runtime_dir}",),
        )
    if not full_verify and _fast_check_manifest(
        runtime_dir,
        manifest_filename=PYODIDE_MANIFEST_FILENAME,
        version_key="pyodide_version",
        expected_version=PYODIDE_VERSION,
        expected_hashes=PYODIDE_FILE_SHA256,
    ):
        return RuntimeCacheCheck(valid=True, method="fast_cache_check", errors=())

    ok, errs = verify_pyodide_runtime(runtime_dir)
    return RuntimeCacheCheck(valid=ok, method="sha256", errors=tuple(errs))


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


def _runtime_lock_name(kind: str, version: str, target_dir: Path, default_dir: Path) -> str:
    base = f"{kind}-{version}"
    if target_dir.resolve() == default_dir.resolve():
        return base
    suffix = hashlib.sha256(str(target_dir.resolve()).encode("utf-8")).hexdigest()[:12]
    return f"{base}-{suffix}"


def _sha512_file_b64(path: Path) -> str:
    h512 = hashlib.sha512()
    with path.open("rb") as fh:
        while chunk := fh.read(131072):
            h512.update(chunk)
    return base64.b64encode(h512.digest()).decode("ascii")


def _prepare_archive_in_staging(
    staging_archive: Path,
    *,
    resource_name: str,
    source_url: str,
    from_archive: Path | None,
    timeout: float,
    max_attempts: int,
    headers: dict[str, str],
    log: Callable[[str], None],
) -> None:
    if from_archive is not None:
        src_archive = Path(from_archive).resolve()
        if not src_archive.is_file():
            raise FileNotFoundError(f"Offline archive not found: {src_archive}")
        log(f"Using local archive {src_archive}")
        shutil.copyfile(src_archive, staging_archive)
        return
    log(f"Downloading {resource_name} from {source_url}...")
    download_file_with_retries(
        source_url,
        staging_archive,
        resource_name=resource_name,
        timeout=timeout,
        max_attempts=max_attempts,
        headers=headers,
        progress_cb=log,
    )


def _extract_tarball_to_dir(
    archive_path: Path,
    extract_dir: Path,
    *,
    resource_name: str,
    wanted_rel_paths: set[str] | None = None,
) -> None:
    extract_dir.mkdir(parents=True, exist_ok=True)
    try:
        with tarfile.open(archive_path, "r:gz") as tf:
            for member in tf.getmembers():
                if not member.isfile():
                    continue
                resolved_target = _safe_tar_extract_target(extract_dir, member.name)
                if resolved_target is None:
                    continue
                rel_posix, dest_file = resolved_target
                if wanted_rel_paths is not None and rel_posix not in wanted_rel_paths:
                    continue
                dest_file.parent.mkdir(parents=True, exist_ok=True)
                src_f = tf.extractfile(member)
                if src_f is not None:
                    with src_f, dest_file.open("wb") as dst_f:
                        shutil.copyfileobj(src_f, dst_f)
    except (tarfile.TarError, EOFError, OSError) as exc:
        raise RuntimeError(
            f"Extraction failed for {resource_name} at stage 'extract' ({archive_path}): {exc}"
        ) from exc


def fetch_pyodide_runtime(
    *,
    dest: Path | None = None,
    source_url: str = PYODIDE_TARBALL_URL,
    from_archive: Path | None = None,
    force: bool = False,
    verify_tarball_sha512: bool = True,
    progress_cb: Callable[[str], None] | None = None,
    timeout: float = 120.0,
    max_attempts: int = 3,
    lock_timeout: float = 60.0,
) -> Path:
    """Download/extract pinned Pyodide 314.0.8 runtime and verify trusted SHA-256 hashes."""
    target_dir = (dest or default_user_cache_dir()).resolve()
    log = progress_cb or (lambda _msg: None)
    resource_name = f"Pyodide {PYODIDE_VERSION}"

    if not force:
        ok, _ = verify_pyodide_runtime(target_dir)
        if ok:
            log(f"Pyodide {PYODIDE_VERSION} already cached and verified at {target_dir}")
            return target_dir

    from pyfront.provisioning.locks import CacheLock

    lock_name = _runtime_lock_name("pyodide", PYODIDE_VERSION, target_dir, default_user_cache_dir())
    with CacheLock(lock_name, timeout=lock_timeout, on_wait=log):
        if not force:
            ok, _ = verify_pyodide_runtime(target_dir)
            if ok:
                log(f"Pyodide {PYODIDE_VERSION} already cached and verified at {target_dir}")
                return target_dir

        target_dir.parent.mkdir(parents=True, exist_ok=True)
        _cleanup_abandoned_runtime_dirs(target_dir.parent, target_dir.name)
        work_dir = (
            target_dir.parent
            / f".pyfront-staging-{target_dir.name}-{os.getpid()}-{uuid.uuid4().hex[:8]}"
        )
        work_dir.mkdir(parents=True, exist_ok=True)
        try:
            archive_path = work_dir / f"pyodide-{PYODIDE_VERSION}.tgz"
            _prepare_archive_in_staging(
                archive_path,
                resource_name=resource_name,
                source_url=source_url,
                from_archive=from_archive,
                timeout=timeout,
                max_attempts=max_attempts,
                headers={"User-Agent": f"PyFront/{PYODIDE_VERSION}"},
                log=log,
            )

            if verify_tarball_sha512 and from_archive is None and source_url == PYODIDE_TARBALL_URL:
                actual_b64 = _sha512_file_b64(archive_path)
                if actual_b64 != PYODIDE_TARBALL_SHA512_B64:
                    raise RuntimeError(
                        "Downloaded Pyodide tarball failed SHA-512 integrity check! "
                        f"Expected {PYODIDE_TARBALL_SHA512_B64}, got {actual_b64}"
                    )
                log("Tarball SHA-512 integrity verified.")

            extract_dir = (work_dir / "extracted").resolve()
            _extract_tarball_to_dir(
                archive_path,
                extract_dir,
                resource_name=resource_name,
            )

            ok, errs = verify_pyodide_runtime(extract_dir)
            if not ok:
                raise RuntimeError(
                    "Extracted Pyodide failed SHA-256 verification: " + "; ".join(errs)
                )

            manifest = {
                "manifest_version": MANIFEST_SCHEMA_VERSION,
                "version": PYODIDE_VERSION,
                "pyodide_version": PYODIDE_VERSION,
                "source": str(from_archive) if from_archive else source_url,
                "fetched_at_utc": datetime.now(UTC).isoformat(),
                "files": PYODIDE_FILE_SHA256,
                "file_stats": _collect_file_stats(extract_dir, PYODIDE_FILE_SHA256),
            }
            (extract_dir / PYODIDE_MANIFEST_FILENAME).write_text(
                json.dumps(manifest, indent=2), encoding="utf-8"
            )

            _atomic_replace_directory(
                extract_dir,
                target_dir,
                resource_name=resource_name,
            )
            log(f"Pyodide {PYODIDE_VERSION} verified and ready at {target_dir}")
            return target_dir
        finally:
            shutil.rmtree(work_dir, ignore_errors=True)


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


def check_three_cache(
    runtime_dir: Path,
    *,
    full_verify: bool = False,
) -> RuntimeCacheCheck:
    """Inspect Three.js runtime cache; falls back to full SHA-256 on any fast-check discrepancy."""
    if not runtime_dir.is_dir():
        return RuntimeCacheCheck(
            valid=False,
            method="none",
            errors=(f"Directory does not exist: {runtime_dir}",),
        )
    if not full_verify and _fast_check_manifest(
        runtime_dir,
        manifest_filename=THREE_MANIFEST_FILENAME,
        version_key="version",
        expected_version=THREE_VERSION,
        expected_hashes=THREE_FILE_SHA256,
    ):
        return RuntimeCacheCheck(valid=True, method="fast_cache_check", errors=())

    ok, errs = verify_three_runtime(runtime_dir)
    return RuntimeCacheCheck(valid=ok, method="sha256", errors=tuple(errs))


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
    timeout: float = 120.0,
    max_attempts: int = 3,
    lock_timeout: float = 60.0,
) -> Path:
    """Download/extract pinned Three.js 0.187.0 runtime assets and verify integrity hashes."""
    target_dir = (dest or default_three_cache_dir()).resolve()
    log = progress_cb or (lambda _msg: None)
    resource_name = f"Three.js {THREE_VERSION}"

    if not force:
        ok, _ = verify_three_runtime(target_dir)
        if ok:
            log(f"Verified Three.js {THREE_VERSION} already present at {target_dir}")
            return target_dir

    from pyfront.provisioning.locks import CacheLock

    lock_name = _runtime_lock_name("three", THREE_VERSION, target_dir, default_three_cache_dir())
    with CacheLock(lock_name, timeout=lock_timeout, on_wait=log):
        if not force:
            ok, _ = verify_three_runtime(target_dir)
            if ok:
                log(f"Verified Three.js {THREE_VERSION} already present at {target_dir}")
                return target_dir

        target_dir.parent.mkdir(parents=True, exist_ok=True)
        _cleanup_abandoned_runtime_dirs(target_dir.parent, target_dir.name)
        work_dir = (
            target_dir.parent
            / f".pyfront-staging-{target_dir.name}-{os.getpid()}-{uuid.uuid4().hex[:8]}"
        )
        work_dir.mkdir(parents=True, exist_ok=True)
        try:
            archive_path = work_dir / f"three-{THREE_VERSION}.tgz"
            _prepare_archive_in_staging(
                archive_path,
                resource_name=resource_name,
                source_url=source_url,
                from_archive=from_archive,
                timeout=timeout,
                max_attempts=max_attempts,
                headers={"User-Agent": "pyfront-cli/0.1"},
                log=log,
            )

            if verify_tarball_sha512:
                digest_b64 = _sha512_file_b64(archive_path)
                if digest_b64 != THREE_TARBALL_SHA512_B64:
                    raise RuntimeError(
                        "Three.js archive SHA-512 integrity check failed! "
                        f"Expected {THREE_TARBALL_SHA512_B64}, got {digest_b64}."
                    )
                log("Three.js tarball SHA-512 integrity verified.")

            extract_dir = (work_dir / "extracted").resolve()
            _extract_tarball_to_dir(
                archive_path,
                extract_dir,
                resource_name=resource_name,
                wanted_rel_paths=set(THREE_FILE_SHA256),
            )

            ok, errs = verify_three_runtime(extract_dir)
            if not ok:
                raise RuntimeError(
                    "Extracted Three.js failed SHA-256 verification: " + "; ".join(errs)
                )

            manifest = {
                "manifest_version": MANIFEST_SCHEMA_VERSION,
                "package": "three",
                "version": THREE_VERSION,
                "license": THREE_LICENSE,
                "source": str(from_archive) if from_archive else source_url,
                "tarball_sha512": f"sha512-{THREE_TARBALL_SHA512_B64}",
                "tarball_sha256": _sha256_file(archive_path),
                "fetched_at_utc": datetime.now(UTC).isoformat(),
                "files": THREE_FILE_SHA256,
                "file_stats": _collect_file_stats(extract_dir, THREE_FILE_SHA256),
            }
            (extract_dir / THREE_MANIFEST_FILENAME).write_text(
                json.dumps(manifest, indent=2), encoding="utf-8"
            )

            _atomic_replace_directory(
                extract_dir,
                target_dir,
                resource_name=resource_name,
            )
            log(f"Three.js {THREE_VERSION} verified and ready at {target_dir}")
            return target_dir
        finally:
            shutil.rmtree(work_dir, ignore_errors=True)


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
