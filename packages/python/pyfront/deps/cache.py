"""Offline-capable client package fetching, SHA-256 verification, and diagnostics."""

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from pyfront.browser_runtime.assets import PYODIDE_VERSION

from .resolver import LockedPackage, PyFrontLock


def default_package_cache_dir(
    project_dir: Path | None = None,
    *,
    pyodide_version: str = PYODIDE_VERSION,
) -> Path:
    """Return local self-hosted cache directory for client Python package wheels."""
    if project_dir is not None:
        return (project_dir / ".pyfront" / "packages" / pyodide_version).resolve()
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        return (base / "pyfront" / "packages" / pyodide_version).resolve()
    xdg = os.environ.get("XDG_CACHE_HOME")
    base = Path(xdg) if xdg else (Path.home() / ".cache")
    return (base / "pyfront" / "packages" / pyodide_version).resolve()


def resolve_package_cache_dir(
    project_dir: Path | None = None,
    *,
    pyodide_version: str = PYODIDE_VERSION,
) -> Path | None:
    """Locate an existing client package cache directory (project-local first, then user cache)."""
    candidates: list[Path] = []
    if project_dir is not None:
        candidates.append((project_dir / ".pyfront" / "packages" / pyodide_version).resolve())
    candidates.append(default_package_cache_dir(None, pyodide_version=pyodide_version))
    for cand in candidates:
        if cand.is_dir():
            return cand
    return None


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(65536):
            h.update(chunk)
    return h.hexdigest()


@dataclass(frozen=True, slots=True)
class PackageDiagnostics:
    ready: bool
    cache_dir: Path
    total_locked: int
    cached_ok: int
    missing: tuple[str, ...]
    corrupt: tuple[str, ...]

    def format_summary(self) -> str:
        lines = [
            f"Client Packages: {self.cached_ok}/{self.total_locked} verified in {self.cache_dir}"
        ]
        if self.missing:
            lines.append(f"  Missing: {', '.join(self.missing)}")
        if self.corrupt:
            lines.append(f"  Hash mismatch: {', '.join(self.corrupt)}")
        return "\n".join(lines)


def verify_client_packages(lock: PyFrontLock, cache_dir: Path) -> PackageDiagnostics:
    """Verify every locked client package file on disk against `pyfront.lock.json` SHA-256."""
    missing: list[str] = []
    corrupt: list[str] = []
    ok_count = 0
    for _key, pkg in sorted(lock.packages.items()):
        fpath = (cache_dir / pkg.file_name).resolve()
        if not fpath.is_relative_to(cache_dir.resolve()) or not fpath.is_file():
            missing.append(pkg.file_name)
            continue
        if _sha256_file(fpath) != pkg.sha256:
            corrupt.append(pkg.file_name)
            continue
        ok_count += 1
    return PackageDiagnostics(
        ready=(len(missing) == 0 and len(corrupt) == 0),
        cache_dir=cache_dir.resolve(),
        total_locked=len(lock.packages),
        cached_ok=ok_count,
        missing=tuple(missing),
        corrupt=tuple(corrupt),
    )


def _fetch_single_package(
    pkg: LockedPackage,
    dest_file: Path,
    *,
    from_wheelhouse: Path | None,
    allow_network: bool,
    pyodide_package_base_url: str,
) -> None:
    if from_wheelhouse is not None:
        src = (from_wheelhouse / pkg.file_name).resolve()
        if src.is_file():
            if _sha256_file(src) != pkg.sha256:
                raise RuntimeError(f"SHA-256 mismatch for local wheel {src}")
            shutil.copy2(src, dest_file)
            return

    if not allow_network:
        raise FileNotFoundError(
            f"Offline package missing from wheelhouse: {pkg.file_name}. "
            "Supply --from-wheelhouse or omit --offline to fetch from Pyodide CDN."
        )

    url = f"{pyodide_package_base_url.rstrip('/')}/{pkg.file_name}"
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp) / pkg.file_name
        urllib.request.urlretrieve(url, tmp_path)  # noqa: S310
        actual = _sha256_file(tmp_path)
        if actual != pkg.sha256:
            raise RuntimeError(
                f"SHA-256 verification failed for {pkg.file_name}: "
                f"expected {pkg.sha256}, got {actual}"
            )
        shutil.copy2(tmp_path, dest_file)


def fetch_client_packages(
    lock: PyFrontLock,
    *,
    dest_dir: Path | None = None,
    from_wheelhouse: Path | None = None,
    allow_network: bool = True,
    pyodide_package_base_url: str | None = None,
    force: bool = False,
    progress_cb: Callable[[str], None] | None = None,
) -> Path:
    """Populate `dest_dir` with verified browser wheels from wheelhouse or Pyodide CDN."""
    cache_dir = (
        dest_dir or default_package_cache_dir(pyodide_version=lock.pyodide_version)
    ).resolve()
    cache_dir.mkdir(parents=True, exist_ok=True)
    log = progress_cb or (lambda _m: None)
    base_url = (
        pyodide_package_base_url
        or f"https://cdn.jsdelivr.net/pyodide/v{lock.pyodide_version}/full"
    )

    for _key, pkg in sorted(lock.packages.items()):
        dest_file = (cache_dir / pkg.file_name).resolve()
        if not dest_file.is_relative_to(cache_dir):
            raise RuntimeError(f"Invalid package filename: {pkg.file_name!r}")
        if not force and dest_file.is_file() and _sha256_file(dest_file) == pkg.sha256:
            log(f"Cached {pkg.name} ({pkg.version}) OK")
            continue
        log(f"Fetching {pkg.name}=={pkg.version} ({pkg.file_name})...")
        _fetch_single_package(
            pkg,
            dest_file,
            from_wheelhouse=from_wheelhouse,
            allow_network=allow_network,
            pyodide_package_base_url=base_url,
        )
    return cache_dir
