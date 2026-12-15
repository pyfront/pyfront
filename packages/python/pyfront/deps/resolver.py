"""Browser compatibility validation, transitive dependency resolution, and lockfiles."""

from __future__ import annotations

import hashlib
import json
import os
import re
import uuid
import zipfile
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pyfront.browser_runtime.assets import (
    PYODIDE_VERSION,
    _replace_file_with_retry,
    resolve_pyodide_dir,
)

from .config import SERVER_ONLY_PACKAGES, PyFrontConfig

_REQ_RE = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]*\])?\s*(.*?)\s*$")
_CLAUSE_RE = re.compile(r"^(~=|==|!=|>=|<=|>|<)\s*([A-Za-z0-9._*+-]+)$")
_VER_PART_RE = re.compile(r"^(\d+(?:\.\d+)*)")


class IncompatiblePackageError(RuntimeError):
    """Raised when a browser dependency cannot be resolved cleanly for Pyodide WebAssembly."""


class LockfileError(RuntimeError):
    """Raised when `pyfront.lock.json` is missing, unreadable, or structurally invalid."""


class LockfileDriftError(LockfileError):
    """Raised when `pyfront.lock.json` is out of date relative to `pyfront.toml`."""

    def __init__(self, message: str, *, freshness: LockfileFreshness | None = None) -> None:
        super().__init__(message)
        self.freshness = freshness


@dataclass(frozen=True, slots=True)
class LockfileFreshness:
    """Comparison result between `PyFrontConfig` and an existing `PyFrontLock`."""

    is_fresh: bool
    reasons: tuple[str, ...] = ()
    missing_direct_dependencies: tuple[str, ...] = ()
    extra_direct_dependencies: tuple[str, ...] = ()
    constraint_mismatches: tuple[str, ...] = ()
    preload_mismatch: bool = False
    runtime_mismatch: bool = False

    def format_reasons(self) -> str:
        return "; ".join(self.reasons) if self.reasons else "Lockfile matches configuration."


@dataclass(frozen=True, slots=True)
class RequirementSpec:
    name: str
    clauses: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class LockedPackage:
    name: str
    version: str
    file_name: str
    sha256: str
    depends: tuple[str, ...]
    imports: tuple[str, ...]
    source: str  # "pyodide" | "wheelhouse"
    package_type: str = "package"
    install_dir: str = "site"
    pure_python: bool = True


@dataclass(frozen=True, slots=True)
class PyFrontLock:
    lock_version: int
    engine: str
    pyodide_version: str
    python_version: str
    abi_version: str
    platform: str
    direct_dependencies: tuple[str, ...]
    preload: tuple[str, ...]
    packages: dict[str, LockedPackage]

    def digest(self) -> str:
        canonical = json.dumps(
            {
                "version": self.pyodide_version,
                "packages": {
                    k: {"version": v.version, "sha256": v.sha256}
                    for k, v in sorted(self.packages.items())
                },
            },
            sort_keys=True,
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def normalize_package_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _strip_marker(raw: str) -> tuple[str, str | None]:
    if ";" in raw:
        head, marker = raw.split(";", 1)
        return head.strip(), marker.strip()
    return raw.strip(), None


def _marker_applies_to_browser(marker: str | None) -> bool:
    if not marker:
        return True
    low = marker.lower()
    if "extra ==" in low or "extra==" in low:
        return False
    return not ("win32" in low or "windows" in low or "darwin" in low)


def parse_requirement(spec: str) -> RequirementSpec:
    head, _marker = _strip_marker(spec)
    m = _REQ_RE.match(head)
    if not m:
        raise IncompatiblePackageError(f"Malformed dependency specification: {spec!r}")
    norm_name = normalize_package_name(m.group(1))
    rest = m.group(2).strip()
    clauses: list[tuple[str, str]] = []
    if rest:
        for raw_clause in rest.split(","):
            part = raw_clause.strip()
            if not part:
                continue
            cm = _CLAUSE_RE.match(part)
            if not cm:
                raise IncompatiblePackageError(
                    f"Unsupported version specifier {part!r} in requirement {spec!r}."
                )
            clauses.append((cm.group(1), cm.group(2)))
    return RequirementSpec(name=norm_name, clauses=tuple(clauses))


def _ver_tuple(ver: str) -> tuple[int, ...]:
    m = _VER_PART_RE.match(ver.strip())
    if not m:
        return (0,)
    return tuple(int(p) for p in m.group(1).split("."))


def _cmp_ver(left: str, right: str) -> int:
    a = list(_ver_tuple(left))
    b = list(_ver_tuple(right))
    n = max(len(a), len(b))
    a.extend([0] * (n - len(a)))
    b.extend([0] * (n - len(b)))
    return -1 if a < b else (1 if a > b else 0)


def _version_matches(candidate: str, clauses: tuple[tuple[str, str], ...]) -> bool:
    for op, target in clauses:
        if op == "==":
            if target.endswith(".*"):
                prefix = target[:-2]
                if candidate != prefix and not candidate.startswith(f"{prefix}."):
                    return False
            elif _cmp_ver(candidate, target) != 0:
                return False
        elif op == "!=":
            if _cmp_ver(candidate, target) == 0:
                return False
        elif op == ">=":
            if _cmp_ver(candidate, target) < 0:
                return False
        elif op == "<=":
            if _cmp_ver(candidate, target) > 0:
                return False
        elif op == ">":
            if _cmp_ver(candidate, target) <= 0:
                return False
        elif op == "<":
            if _cmp_ver(candidate, target) >= 0:
                return False
        elif op == "~=":
            target_t = _ver_tuple(target)
            if len(target_t) >= 2:
                upper: tuple[int, ...] = (*target_t[:-2], target_t[-2] + 1)
            else:
                upper = (target_t[0] + 1,) if target_t else (1,)
            if _cmp_ver(candidate, target) < 0 or _ver_tuple(candidate) >= upper:
                return False
    return True


def _sha256_bytes(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(65536):
            h.update(chunk)
    return h.hexdigest()


@dataclass(frozen=True, slots=True)
class _WheelInfo:
    name: str
    version: str
    file_name: str
    sha256: str
    depends: tuple[str, ...]
    imports: tuple[str, ...]
    pure_python: bool
    path: Path


def inspect_local_wheel(wheel_path: Path) -> _WheelInfo:
    """Validate a `.whl` file for browser Pyodide compatibility and extract metadata."""
    fname = wheel_path.name
    stem = fname[:-4] if fname.endswith(".whl") else fname
    parts = stem.split("-")
    if len(parts) < 5:
        raise IncompatiblePackageError(f"Invalid wheel filename format: {fname!r}")

    plat_tag = parts[-1]
    py_tag = parts[-3]
    pure_python = plat_tag == "any" and ("py3" in py_tag or "py2.py3" in py_tag)
    wasm_compatible = "wasm32" in plat_tag or "emscripten" in plat_tag
    if not (pure_python or wasm_compatible):
        raise IncompatiblePackageError(
            f"Wheel {fname!r} targets platform {plat_tag!r}, which cannot run in "
            "Pyodide WebAssembly (requires pure Python 'py3-none-any' or emscripten wasm32 wheel)."
        )

    pkg_name = normalize_package_name(parts[0])
    pkg_version = parts[1]
    depends: list[str] = []
    imports: set[str] = set()

    with zipfile.ZipFile(wheel_path, "r") as zf:
        names = zf.namelist()
        meta_files = [n for n in names if n.endswith(".dist-info/METADATA")]
        top_files = [n for n in names if n.endswith(".dist-info/top_level.txt")]
        if meta_files:
            meta_txt = zf.read(meta_files[0]).decode("utf-8", errors="replace")
            for line in meta_txt.splitlines():
                if line.startswith("Name:"):
                    pkg_name = normalize_package_name(line.split(":", 1)[1].strip())
                elif line.startswith("Version:"):
                    pkg_version = line.split(":", 1)[1].strip()
                elif line.startswith("Requires-Dist:"):
                    raw_req = line.split(":", 1)[1].strip()
                    head, marker = _strip_marker(raw_req)
                    if _marker_applies_to_browser(marker):
                        depends.append(head)
        if top_files:
            top_txt = zf.read(top_files[0]).decode("utf-8", errors="replace")
            for line in top_txt.splitlines():
                clean = line.strip()
                if clean:
                    imports.add(clean)
        if not imports:
            for member in names:
                if ".dist-info/" in member or member.startswith("__"):
                    continue
                first = member.split("/", 1)[0]
                mod = first[:-3] if first.endswith(".py") else first
                if mod.isidentifier():
                    imports.add(mod)

    return _WheelInfo(
        name=pkg_name,
        version=pkg_version,
        file_name=fname,
        sha256=_sha256_bytes(wheel_path),
        depends=tuple(depends),
        imports=tuple(sorted(imports)) or (pkg_name.replace("-", "_"),),
        pure_python=pure_python,
        path=wheel_path,
    )


def _scan_wheelhouse(wheelhouse_dir: Path | None) -> dict[str, list[_WheelInfo]]:
    catalog: dict[str, list[_WheelInfo]] = {}
    if wheelhouse_dir is None or not wheelhouse_dir.is_dir():
        return catalog
    for whl in sorted(wheelhouse_dir.glob("*.whl")):
        info = inspect_local_wheel(whl)
        catalog.setdefault(info.name, []).append(info)
    return catalog


def resolve_client_dependencies(
    config: PyFrontConfig,
    *,
    pyodide_dir: Path | None = None,
    wheelhouse_dir: Path | None = None,
) -> PyFrontLock:
    """Resolve and verify transitive client dependencies against Pyodide and local wheels."""
    resolved_dir = resolve_pyodide_dir(pyodide_dir)
    if resolved_dir is None:
        raise IncompatiblePackageError(
            f"Pyodide {PYODIDE_VERSION} assets are required to resolve client dependencies. "
            "Run `pyfront runtime fetch` first."
        )
    lock_json_path = resolved_dir / "pyodide-lock.json"
    if not lock_json_path.is_file():
        raise IncompatiblePackageError(f"Missing {lock_json_path}")

    pyodide_lock = json.loads(lock_json_path.read_text(encoding="utf-8"))
    info = dict(pyodide_lock.get("info", {}))
    py_pkgs: dict[str, dict[str, Any]] = pyodide_lock.get("packages", {})
    by_norm = {normalize_package_name(k): k for k in py_pkgs}

    eff_wheelhouse = wheelhouse_dir
    if eff_wheelhouse is None and config.client.wheelhouse:
        eff_wheelhouse = (config.project_dir / config.client.wheelhouse).resolve()
    local_catalog = _scan_wheelhouse(eff_wheelhouse)

    queue: deque[str] = deque(config.client.dependencies)
    resolved: dict[str, LockedPackage] = {}
    constraints_seen: dict[str, list[tuple[str, str]]] = {}

    while queue:
        raw_req = queue.popleft()
        req = parse_requirement(raw_req)
        if req.name in SERVER_ONLY_PACKAGES:
            raise IncompatiblePackageError(
                f"Server-only package {req.name!r} is forbidden in browser dependency graph."
            )
        constraints_seen.setdefault(req.name, []).extend(req.clauses)
        merged_clauses = tuple(constraints_seen[req.name])

        if req.name in resolved:
            if not _version_matches(resolved[req.name].version, merged_clauses):
                raise IncompatiblePackageError(
                    f"Version conflict for {req.name!r}: locked {resolved[req.name].version}, "
                    f"incompatible with {raw_req!r}."
                )
            continue

        local_matches = [
            w
            for w in local_catalog.get(req.name, [])
            if _version_matches(w.version, merged_clauses)
        ]
        if local_matches:
            # Prefer highest compatible version in wheelhouse
            chosen = sorted(local_matches, key=lambda w: _ver_tuple(w.version))[-1]
            dep_names = tuple(parse_requirement(d).name for d in chosen.depends)
            resolved[req.name] = LockedPackage(
                name=req.name,
                version=chosen.version,
                file_name=chosen.file_name,
                sha256=chosen.sha256,
                depends=dep_names,
                imports=chosen.imports,
                source="wheelhouse",
                package_type="package",
                install_dir="site",
                pure_python=chosen.pure_python,
            )
            queue.extend(chosen.depends)
            continue

        orig_key = by_norm.get(req.name)
        if orig_key is None:
            raise IncompatiblePackageError(
                f"Client package {raw_req!r} was not found in Pyodide {PYODIDE_VERSION} lockfile "
                "or configured wheelhouse. Pure-Python wheels must be placed in a local wheelhouse "
                "or declared from the Pyodide package catalog."
            )
        meta = py_pkgs[orig_key]
        pkg_ver = str(meta.get("version", "0.0.0"))
        if not _version_matches(pkg_ver, merged_clauses):
            raise IncompatiblePackageError(
                f"Pyodide {PYODIDE_VERSION} provides {orig_key}=={pkg_ver}, which does not "
                f"satisfy {raw_req!r}."
            )
        raw_deps = [str(d) for d in meta.get("depends", ())]
        norm_deps = tuple(normalize_package_name(d) for d in raw_deps)
        file_name = str(meta.get("file_name", ""))
        pure_py = file_name.endswith(("-py3-none-any.whl", "-py2.py3-none-any.whl"))
        resolved[req.name] = LockedPackage(
            name=orig_key,
            version=pkg_ver,
            file_name=file_name,
            sha256=str(meta.get("sha256", "")),
            depends=norm_deps,
            imports=tuple(str(i) for i in meta.get("imports", (orig_key.replace("-", "_"),))),
            source="pyodide",
            package_type=str(meta.get("package_type", "package")),
            install_dir=str(meta.get("install_dir", "site")),
            pure_python=pure_py,
        )
        queue.extend(raw_deps)

    preload_norm = tuple(
        parse_requirement(p).name for p in (config.client.preload or config.client.dependencies)
    )
    direct_norm = tuple(parse_requirement(d).name for d in config.client.dependencies)
    return PyFrontLock(
        lock_version=1,
        engine=config.runtime.engine,
        pyodide_version=config.runtime.version,
        python_version=str(info.get("python", config.runtime.python)),
        abi_version=str(info.get("abi_version", "2026_0")),
        platform=str(info.get("platform", "emscripten_5_0_3")),
        direct_dependencies=direct_norm,
        preload=preload_norm,
        packages=resolved,
    )


_SHA256_HEX_RE = re.compile(r"^[0-9a-fA-F]{64}$")


def validate_lockfile_structure(lock: PyFrontLock) -> list[str]:
    """Verify structural integrity and safety invariants of a loaded `PyFrontLock`."""
    errors: list[str] = []
    if lock.lock_version != 1:
        errors.append(
            f"Unsupported pyfront_lock_version={lock.lock_version}; expected version 1."
        )
    if not lock.engine:
        errors.append("Lockfile missing runtime.engine.")
    if not lock.pyodide_version:
        errors.append("Lockfile missing runtime.pyodide_version.")
    for key, pkg in sorted(lock.packages.items()):
        norm_pkg = normalize_package_name(pkg.name)
        if norm_pkg in SERVER_ONLY_PACKAGES:
            errors.append(f"Lockfile contains forbidden server-only package {pkg.name!r}.")
        if (
            not pkg.file_name
            or "\x00" in pkg.file_name
            or "/" in pkg.file_name
            or "\\" in pkg.file_name
            or ":" in pkg.file_name
            or ".." in pkg.file_name
        ):
            errors.append(f"Lockfile package {key!r} has unsafe filename {pkg.file_name!r}.")
        if not pkg.version:
            errors.append(f"Lockfile package {key!r} is missing a version.")
        if not _SHA256_HEX_RE.match(pkg.sha256):
            errors.append(f"Lockfile package {key!r} has invalid SHA-256 digest {pkg.sha256!r}.")
    return errors


def _python_minor(version: str) -> str:
    parts = [p for p in version.strip().split(".") if p]
    return ".".join(parts[:2]) if len(parts) >= 2 else version.strip()


def check_lockfile_freshness(config: PyFrontConfig, lock: PyFrontLock) -> LockfileFreshness:
    """Compare `config` against `lock` without mutating any lockfile on disk."""
    reasons: list[str] = []
    runtime_mismatch = False
    preload_mismatch = False

    struct_errors = validate_lockfile_structure(lock)
    if struct_errors:
        reasons.extend(struct_errors)

    if lock.engine != config.runtime.engine:
        runtime_mismatch = True
        reasons.append(
            f"Runtime engine changed: lockfile={lock.engine!r}, config={config.runtime.engine!r}"
        )
    if lock.pyodide_version != config.runtime.version:
        runtime_mismatch = True
        reasons.append(
            f"Pyodide version changed: lockfile={lock.pyodide_version!r}, "
            f"config={config.runtime.version!r}"
        )
    lock_minor = _python_minor(lock.python_version)
    if lock_minor != config.runtime.python:
        runtime_mismatch = True
        reasons.append(
            f"Python target changed: lockfile={lock_minor!r}, config={config.runtime.python!r}"
        )

    cfg_reqs = [parse_requirement(spec) for spec in config.client.dependencies]
    cfg_by_name = {req.name: req for req in cfg_reqs}
    lock_direct = {normalize_package_name(d) for d in lock.direct_dependencies}

    missing_direct = tuple(sorted(set(cfg_by_name) - lock_direct))
    extra_direct = tuple(sorted(lock_direct - set(cfg_by_name)))
    if missing_direct:
        reasons.append(
            "Config adds direct client dependencies missing from lockfile: "
            + ", ".join(missing_direct)
        )
    if extra_direct:
        reasons.append(
            "Lockfile contains stale direct dependencies removed from config: "
            + ", ".join(extra_direct)
        )

    pkg_by_norm = {normalize_package_name(k): v for k, v in lock.packages.items()}
    constraint_mismatches: list[str] = []
    for req in cfg_reqs:
        locked_pkg = lock.packages.get(req.name) or pkg_by_norm.get(req.name)
        if locked_pkg is None:
            constraint_mismatches.append(f"{req.name} (missing from locked packages)")
            continue
        if req.clauses and not _version_matches(locked_pkg.version, req.clauses):
            spec_str = ",".join(f"{op}{ver}" for op, ver in req.clauses)
            constraint_mismatches.append(
                f"{req.name}: locked {locked_pkg.version} does not satisfy {spec_str}"
            )
    if constraint_mismatches:
        reasons.append("Version constraints drifted: " + "; ".join(constraint_mismatches))

    cfg_preload = tuple(
        parse_requirement(p).name for p in (config.client.preload or config.client.dependencies)
    )
    lock_preload = tuple(normalize_package_name(p) for p in lock.preload)
    if cfg_preload != lock_preload:
        preload_mismatch = True
        reasons.append(
            f"Preload packages changed: lockfile={list(lock_preload)}, config={list(cfg_preload)}"
        )

    return LockfileFreshness(
        is_fresh=len(reasons) == 0,
        reasons=tuple(reasons),
        missing_direct_dependencies=missing_direct,
        extra_direct_dependencies=extra_direct,
        constraint_mismatches=tuple(constraint_mismatches),
        preload_mismatch=preload_mismatch,
        runtime_mismatch=runtime_mismatch,
    )


def write_lockfile(lock: PyFrontLock, path: Path, *, lock_timeout: float = 60.0) -> Path:
    """Serialize `PyFrontLock` atomically and deterministically to `pyfront.lock.json`."""
    payload = {
        "pyfront_lock_version": lock.lock_version,
        "runtime": {
            "engine": lock.engine,
            "pyodide_version": lock.pyodide_version,
            "python_version": lock.python_version,
            "abi_version": lock.abi_version,
            "platform": lock.platform,
        },
        "direct_dependencies": list(lock.direct_dependencies),
        "preload": list(lock.preload),
        "packages": {
            key: {
                "name": pkg.name,
                "version": pkg.version,
                "file_name": pkg.file_name,
                "sha256": pkg.sha256,
                "depends": list(pkg.depends),
                "imports": list(pkg.imports),
                "source": pkg.source,
                "package_type": pkg.package_type,
                "install_dir": pkg.install_dir,
                "pure_python": pkg.pure_python,
            }
            for key, pkg in sorted(lock.packages.items())
        },
    }
    serialized = json.dumps(payload, indent=2) + "\n"
    target = Path(path).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    lock_name = f"lockfile-{hashlib.sha256(str(target).encode('utf-8')).hexdigest()[:16]}"

    from pyfront.provisioning.locks import CacheLock

    with CacheLock(lock_name, timeout=lock_timeout):
        tmp_path = target.parent / f".{target.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp"
        try:
            with tmp_path.open("w", encoding="utf-8") as fh:
                fh.write(serialized)
                fh.flush()
                os.fsync(fh.fileno())
            _replace_file_with_retry(tmp_path, target)
        finally:
            tmp_path.unlink(missing_ok=True)
    return target


def resolve_or_load_lockfile(
    config: PyFrontConfig,
    lock_path: Path,
    *,
    mode: Literal["auto", "locked", "frozen"] = "auto",
    pyodide_dir: Path | None = None,
    wheelhouse_dir: Path | None = None,
    write_new: bool = True,
    lock_timeout: float = 60.0,
) -> tuple[PyFrontLock | None, LockfileFreshness | None, bool]:
    """Load, validate, or generate `pyfront.lock.json` honoring `auto`/`locked`/`frozen` modes.

    Returns `(lock_or_none, freshness_or_none, wrote_lockfile)`.
    """
    target = Path(lock_path).resolve()

    if mode not in ("auto", "locked", "frozen"):
        raise ValueError(f"Unsupported lock resolution mode: {mode!r}")

    if mode in ("locked", "frozen"):
        if not target.is_file():
            raise LockfileError(
                f"Lockfile required in {mode} mode, but none found at {target}. "
                "Generate one first with `pyfront deps lock`."
            )
        try:
            lock = load_lockfile(target)
        except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
            raise LockfileError(f"Unreadable or corrupt lockfile at {target}: {exc}") from exc

        struct_errors = validate_lockfile_structure(lock)
        if struct_errors:
            raise LockfileError(
                f"Structurally invalid lockfile at {target}: " + "; ".join(struct_errors)
            )
        if mode == "frozen":
            return lock, None, False

        freshness = check_lockfile_freshness(config, lock)
        if not freshness.is_fresh:
            raise LockfileDriftError(
                f"Lockfile at {target} is out of date ({freshness.format_reasons()}). "
                "Run `pyfront deps lock` to refresh it.",
                freshness=freshness,
            )
        return lock, freshness, False

    # mode == "auto"
    if target.is_file():
        try:
            lock = load_lockfile(target)
        except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
            raise LockfileError(f"Unreadable or corrupt lockfile at {target}: {exc}") from exc
        struct_errors = validate_lockfile_structure(lock)
        if struct_errors:
            raise LockfileError(
                f"Structurally invalid lockfile at {target}: " + "; ".join(struct_errors)
            )
        freshness = check_lockfile_freshness(config, lock)
        if not freshness.is_fresh:
            raise LockfileDriftError(
                f"Lockfile at {target} is out of date ({freshness.format_reasons()}). "
                "Update manually with `pyfront deps lock` rather than silently overwriting.",
                freshness=freshness,
            )
        return lock, freshness, False

    if not config.client.dependencies:
        return None, None, False

    if not write_new:
        return None, None, False

    lock = resolve_client_dependencies(
        config,
        pyodide_dir=pyodide_dir,
        wheelhouse_dir=wheelhouse_dir,
    )
    write_lockfile(lock, target, lock_timeout=lock_timeout)
    return lock, check_lockfile_freshness(config, lock), True


def load_lockfile(path: Path) -> PyFrontLock:
    """Load `pyfront.lock.json` from disk."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    rt = raw["runtime"]
    pkgs: dict[str, LockedPackage] = {}
    for key, item in raw.get("packages", {}).items():
        pkgs[key] = LockedPackage(
            name=str(item["name"]),
            version=str(item["version"]),
            file_name=str(item["file_name"]),
            sha256=str(item["sha256"]),
            depends=tuple(str(d) for d in item.get("depends", ())),
            imports=tuple(str(i) for i in item.get("imports", ())),
            source=str(item.get("source", "pyodide")),
            package_type=str(item.get("package_type", "package")),
            install_dir=str(item.get("install_dir", "site")),
            pure_python=bool(item.get("pure_python", True)),
        )
    return PyFrontLock(
        lock_version=int(raw.get("pyfront_lock_version", 1)),
        engine=str(rt["engine"]),
        pyodide_version=str(rt["pyodide_version"]),
        python_version=str(rt["python_version"]),
        abi_version=str(rt["abi_version"]),
        platform=str(rt["platform"]),
        direct_dependencies=tuple(str(d) for d in raw.get("direct_dependencies", ())),
        preload=tuple(str(d) for d in raw.get("preload", ())),
        packages=pkgs,
    )


def build_pyodide_lock_payload(lock: PyFrontLock | None) -> dict[str, Any]:
    """Build a minimal `lockFileContents` object containing only the app's locked packages."""
    if lock is None:
        return {
            "info": {
                "abi_version": "2026_0",
                "arch": "wasm32",
                "platform": "emscripten_5_0_3",
                "python": "3.14.2",
            },
            "packages": {},
        }
    return {
        "info": {
            "abi_version": lock.abi_version,
            "arch": "wasm32",
            "platform": lock.platform,
            "python": lock.python_version,
        },
        "packages": {
            key: {
                "name": pkg.name,
                "version": pkg.version,
                "file_name": pkg.file_name,
                "sha256": pkg.sha256,
                "depends": list(pkg.depends),
                "imports": list(pkg.imports),
                "install_dir": pkg.install_dir,
                "package_type": pkg.package_type,
                "unvendored_tests": False,
            }
            for key, pkg in sorted(lock.packages.items())
        },
    }


def locked_import_names(lock: PyFrontLock | None) -> tuple[str, ...]:
    """Return sorted top-level Python module names unlocked by a `PyFrontLock`."""
    if lock is None:
        return ()
    names: set[str] = set()
    for pkg in lock.packages.values():
        names.update(pkg.imports)
    return tuple(sorted(names))
