"""Structured read-only diagnostics engine powering `pyfront doctor`."""

from __future__ import annotations

import importlib
import importlib.util
import json
import platform
import shutil
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from pyfront import __version__
from pyfront.browser_runtime import assets as runtime_assets
from pyfront.browser_runtime.assets import (
    PYODIDE_MANIFEST_FILENAME,
    PYODIDE_VERSION,
    THREE_MANIFEST_FILENAME,
    THREE_VERSION,
    get_bridge_asset,
    resolve_pyodide_dir,
    resolve_three_dir,
    verify_pyodide_runtime,
    verify_three_runtime,
)
from pyfront.browser_runtime.boundary import collect_client_bundle
from pyfront.browser_runtime.single_file import extract_single_file_client_bundle
from pyfront.deps.cache import resolve_package_cache_dir, verify_client_packages
from pyfront.deps.config import PyFrontConfig, find_pyfront_toml, load_pyfront_toml
from pyfront.deps.resolver import (
    PyFrontLock,
    check_lockfile_freshness,
    load_lockfile,
    locked_import_names,
    resolve_client_dependencies,
    validate_lockfile_structure,
)
from pyfront.provisioning.detect import detect_app_features
from pyfront.provisioning.host import check_host_dependencies


@dataclass(frozen=True, slots=True)
class DoctorCheck:
    name: str
    status: str  # "OK" | "WARN" | "ERROR"
    detail: str
    hint: str | None = None


def _check_runtime_manifest(
    runtime_dir: Path,
    *,
    manifest_filename: str,
    version_key: str,
    expected_version: str,
    expected_files: dict[str, str],
) -> tuple[bool, str | None]:
    """Validate runtime manifest JSON if present (absent manifest is permitted for raw trees)."""
    manifest_path = runtime_dir / manifest_filename
    if not manifest_path.is_file():
        return True, None
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError) as exc:
        return False, f"Corrupt manifest {manifest_filename}: {exc}"
    if not isinstance(data, dict):
        return False, f"Invalid manifest {manifest_filename}: expected JSON object."
    if (
        "manifest_version" in data
        and data["manifest_version"] != runtime_assets.MANIFEST_SCHEMA_VERSION
    ):
        return False, (
            f"Unsupported manifest_version={data['manifest_version']!r} in {manifest_filename}"
        )
    if data.get(version_key) != expected_version:
        return False, (
            f"Manifest version mismatch in {manifest_filename}: "
            f"expected {expected_version!r}, got {data.get(version_key)!r}"
        )
    if data.get("files") != expected_files:
        return False, f"Manifest file map mismatch in {manifest_filename}"
    return True, None


def run_doctor(
    *,
    config_path: Path | None = None,
    pyodide_dir: str | Path | None = None,
    target: str | None = None,
) -> tuple[bool, list[DoctorCheck]]:
    """Run strictly read-only environment, checksum, lockfile, host, and readiness checks."""
    checks: list[DoctorCheck] = []

    # 1. Python environment
    py_ver = platform.python_version()
    py_ok = sys.version_info >= (3, 11)
    checks.append(
        DoctorCheck(
            name="Python environment",
            status="OK" if py_ok else "ERROR",
            detail=f"{py_ver} ({sys.executable})",
            hint=None if py_ok else "Upgrade to Python 3.11 or newer.",
        )
    )

    # 2. PyFront package & bridge assets
    bridge_ok = all(
        get_bridge_asset(fname) is not None for fname in ("main.js", "worker.js", "styles.css")
    )
    checks.append(
        DoctorCheck(
            name="PyFront installation",
            status="OK" if bridge_ok else "ERROR",
            detail=f"pyfront {__version__} (bridge assets={'present' if bridge_ok else 'missing'})",
            hint=None if bridge_ok else "Reinstall pyfront wheel cleanly.",
        )
    )

    # Load target application once if explicitly requested (without side-effect provisioning)
    app_obj: Any = None
    target_error: str | None = None
    if target:
        mod_name, attr_name = target.split(":", 1) if ":" in target else (target, "app")
        if "" not in sys.path:
            sys.path.insert(0, "")
        try:
            mod = importlib.import_module(mod_name)
            app_obj = getattr(mod, attr_name)
        except Exception as exc:  # noqa: BLE001
            target_error = str(exc)

    # 3. Project configuration (pyfront.toml) & read-only host dependency checks
    eff_toml = config_path or find_pyfront_toml(Path.cwd())
    cfg: PyFrontConfig | None = None
    cfg_error: str | None = None
    if eff_toml is None or not eff_toml.is_file():
        checks.append(
            DoctorCheck(
                name="Project configuration",
                status="OK",
                detail="No pyfront.toml (default dependency-free mode)",
            )
        )
    else:
        try:
            cfg = load_pyfront_toml(eff_toml)
            dep_cnt = len(cfg.client.dependencies)
            checks.append(
                DoctorCheck(
                    name="Project configuration",
                    status="OK",
                    detail=f"{eff_toml} (app={cfg.app.name}, {dep_cnt} client dep(s))",
                )
            )
        except Exception as exc:  # noqa: BLE001
            cfg_error = str(exc)
            checks.append(
                DoctorCheck(
                    name="Project configuration",
                    status="ERROR",
                    detail=cfg_error,
                    hint="Fix pyfront.toml syntax or server/client dependency separation.",
                )
            )

    if cfg is not None:
        host_issues = check_host_dependencies(cfg.server.dependencies)
        if not host_issues:
            checks.append(
                DoctorCheck(
                    name="Host Python dependencies",
                    status="OK",
                    detail="No [server].dependencies declared",
                )
            )
        else:
            bad_host = [h for h in host_issues if h.status in ("missing", "incompatible")]
            unknown_host = [h for h in host_issues if h.status == "unknown"]
            if bad_host:
                details = "; ".join(f"{h.requirement} ({h.status})" for h in bad_host)
                checks.append(
                    DoctorCheck(
                        name="Host Python dependencies",
                        status="ERROR",
                        detail=details,
                        hint=(
                            "Run `uv sync` or `python -m pip install -e .` "
                            "(PyFront never mutates host packages)"
                        ),
                    )
                )
            elif unknown_host:
                details = "; ".join(h.message for h in unknown_host)
                checks.append(
                    DoctorCheck(
                        name="Host Python dependencies",
                        status="WARN",
                        detail=details,
                        hint="Verify conditional markers manually with `uv sync`.",
                    )
                )
            else:
                checks.append(
                    DoctorCheck(
                        name="Host Python dependencies",
                        status="OK",
                        detail=f"All {len(host_issues)} declared server dependency(ies) satisfied",
                    )
                )

    # 4. Pyodide runtime availability, manifest validity & SHA-256 integrity
    proj_pyodide_dir = (
        (cfg.project_dir / ".pyfront" / "runtime" / "pyodide" / PYODIDE_VERSION).resolve()
        if (pyodide_dir is None and cfg is not None)
        else None
    )
    resolved = resolve_pyodide_dir(
        proj_pyodide_dir
        if (proj_pyodide_dir is not None and proj_pyodide_dir.is_dir())
        else pyodide_dir
    )
    if resolved is None:
        checks.append(
            DoctorCheck(
                name="Pyodide runtime",
                status="ERROR",
                detail=(
                    f"Pyodide {PYODIDE_VERSION} assets not found locally "
                    "(missing, auto-recoverable)"
                ),
                hint="Run `pyfront setup` (or `pyfront dev app:app`)",
            )
        )
        checks.append(
            DoctorCheck(
                name="Runtime checksums",
                status="WARN",
                detail="Skipped (Pyodide runtime not cached yet)",
                hint="Run `pyfront setup`",
            )
        )
    else:
        checks.append(
            DoctorCheck(
                name="Pyodide runtime",
                status="OK",
                detail=f"{PYODIDE_VERSION} at {resolved}",
            )
        )
        man_ok, man_err = _check_runtime_manifest(
            resolved,
            manifest_filename=PYODIDE_MANIFEST_FILENAME,
            version_key="pyodide_version",
            expected_version=PYODIDE_VERSION,
            expected_files=runtime_assets.PYODIDE_FILE_SHA256,
        )
        sha_ok, errs = verify_pyodide_runtime(resolved)
        if not man_ok:
            checks.append(
                DoctorCheck(
                    name="Runtime checksums",
                    status="ERROR",
                    detail=man_err or "Corrupt Pyodide manifest",
                    hint="Run `pyfront setup --force`",
                )
            )
        else:
            checks.append(
                DoctorCheck(
                    name="Runtime checksums",
                    status="OK" if sha_ok else "ERROR",
                    detail=(
                        "All SHA-256 digests verified"
                        if sha_ok
                        else f"{len(errs)} verification error(s): {errs[0]}"
                    ),
                    hint=None if sha_ok else "Run `pyfront setup --force`",
                )
            )

    # 5. Three.js requirement detection & runtime integrity check
    three_required = False
    three_reason = "Optional Three.js not required by project"
    if cfg is not None:
        if cfg.runtime.three is True:
            three_required = True
            three_reason = "Explicitly required by [runtime].three = true"
        elif cfg.runtime.three is False:
            three_required = False
            three_reason = "Explicitly disabled by [runtime].three = false"
        else:
            try:
                entry_path: Path | None = None
                if cfg.app.client_entry:
                    cand = (cfg.project_dir / cfg.app.client_entry).resolve()
                    if cand.is_file():
                        entry_path = cand
                feats = detect_app_features(app_obj=app_obj, client_file=entry_path)
                three_required = feats.needs_three
                three_reason = feats.three_reason
            except Exception as exc:  # noqa: BLE001
                three_reason = f"Feature detection skipped: {exc}"
    elif app_obj is not None:
        try:
            feats = detect_app_features(app_obj=app_obj)
            three_required = feats.needs_three
            three_reason = feats.three_reason
        except Exception:  # noqa: BLE001
            pass

    proj_three_dir = (
        (cfg.project_dir / ".pyfront" / "runtime" / "three" / THREE_VERSION).resolve()
        if cfg is not None
        else None
    )
    resolved_three = resolve_three_dir(
        proj_three_dir if (proj_three_dir is not None and proj_three_dir.is_dir()) else None
    )
    if resolved_three is None:
        if three_required:
            checks.append(
                DoctorCheck(
                    name="Three.js 3D runtime",
                    status="ERROR",
                    detail=(
                        f"Three.js {THREE_VERSION} required ({three_reason}) "
                        "but missing (auto-recoverable)"
                    ),
                    hint="Run `pyfront setup --with-three` (or `pyfront dev app:app`)",
                )
            )
        else:
            checks.append(
                DoctorCheck(
                    name="Three.js 3D runtime",
                    status="OK",
                    detail=f"Optional Three.js {THREE_VERSION} not required by project",
                )
            )
    else:
        t_man_ok, t_man_err = _check_runtime_manifest(
            resolved_three,
            manifest_filename=THREE_MANIFEST_FILENAME,
            version_key="version",
            expected_version=THREE_VERSION,
            expected_files=runtime_assets.THREE_FILE_SHA256,
        )
        tok, terrs = verify_three_runtime(resolved_three)
        if not t_man_ok:
            checks.append(
                DoctorCheck(
                    name="Three.js 3D runtime",
                    status="ERROR",
                    detail=t_man_err or "Corrupt Three.js manifest",
                    hint="Run `pyfront setup --with-three --force`",
                )
            )
        else:
            checks.append(
                DoctorCheck(
                    name="Three.js 3D runtime",
                    status="OK" if tok else "ERROR",
                    detail=(
                        f"{THREE_VERSION} verified at {resolved_three}"
                        if tok
                        else f"{len(terrs)} verification error(s): {terrs[0]}"
                    ),
                    hint=None if tok else "Run `pyfront setup --with-three --force`",
                )
            )

    # 6. Lockfile structure, freshness/drift & browser wheel cache
    lock: PyFrontLock | None = None
    if cfg is not None and cfg_error is None:
        lock_path = cfg.project_dir / "pyfront.lock.json"
        if cfg.client.dependencies and not lock_path.is_file():
            checks.append(
                DoctorCheck(
                    name="Dependency lockfile",
                    status="ERROR",
                    detail="pyfront.lock.json missing for declared [client].dependencies",
                    hint="Run `pyfront setup` or `pyfront deps lock`",
                )
            )
        elif lock_path.is_file():
            try:
                lock = load_lockfile(lock_path)
            except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
                checks.append(
                    DoctorCheck(
                        name="Dependency lockfile",
                        status="ERROR",
                        detail=f"Corrupt pyfront.lock.json: {exc}",
                        hint="Run `pyfront deps lock`",
                    )
                )
            else:
                struct_errs = validate_lockfile_structure(lock)
                if struct_errs:
                    checks.append(
                        DoctorCheck(
                            name="Dependency lockfile",
                            status="ERROR",
                            detail=f"Invalid lockfile structure: {'; '.join(struct_errs)}",
                            hint="Run `pyfront deps lock`",
                        )
                    )
                else:
                    freshness = check_lockfile_freshness(cfg, lock)
                    if not freshness.is_fresh:
                        checks.append(
                            DoctorCheck(
                                name="Dependency lockfile",
                                status="ERROR",
                                detail=f"Lockfile drift detected: {freshness.format_reasons()}",
                                hint="Run `pyfront deps lock` (or `pyfront setup`)",
                            )
                        )
                    else:
                        checks.append(
                            DoctorCheck(
                                name="Dependency lockfile",
                                status="OK",
                                detail=(
                                    f"{lock_path} ({len(lock.packages)} package(s), "
                                    f"digest={lock.digest()})"
                                ),
                            )
                        )
                if lock.packages:
                    cdir = resolve_package_cache_dir(
                        cfg.project_dir, pyodide_version=lock.pyodide_version
                    )
                    if cdir is None:
                        checks.append(
                            DoctorCheck(
                                name="Client dependency cache",
                                status="ERROR",
                                detail="Local client wheel cache not populated",
                                hint="Run `pyfront setup` or `pyfront deps fetch`",
                            )
                        )
                    else:
                        diag = verify_client_packages(lock, cdir)
                        checks.append(
                            DoctorCheck(
                                name="Client dependency cache",
                                status="OK" if diag.ready else "ERROR",
                                detail=diag.format_summary().replace("\n", "; "),
                                hint=(
                                    None
                                    if diag.ready
                                    else "Run `pyfront setup` or `pyfront deps fetch`"
                                ),
                            )
                        )
        else:
            checks.append(
                DoctorCheck(
                    name="Dependency lockfile",
                    status="OK",
                    detail="No client dependencies declared",
                )
            )

        # Client/server boundary validation
        if cfg.app.client_entry:
            entry = (cfg.project_dir / cfg.app.client_entry).resolve()
            allowed = (
                locked_import_names(lock)
                if lock is not None
                else (
                    locked_import_names(resolve_client_dependencies(cfg, pyodide_dir=resolved))
                    if cfg.client.dependencies and resolved is not None
                    else (() if not cfg.client.dependencies else None)
                )
            )
            try:
                mod, files = collect_client_bundle(entry, allowed_packages=allowed)
                checks.append(
                    DoctorCheck(
                        name="Client/server boundaries",
                        status="OK",
                        detail=f"Verified entry={mod} ({len(files)} file(s))",
                    )
                )
            except Exception as exc:  # noqa: BLE001
                checks.append(
                    DoctorCheck(
                        name="Client/server boundaries",
                        status="ERROR",
                        detail=str(exc),
                        hint="Move server imports/secrets to app.py / @app.server",
                    )
                )

    # 7. Optional explicit import target check (`app:app`)
    if target:
        if target_error is not None or app_obj is None:
            checks.append(
                DoctorCheck(
                    name="Target application",
                    status="ERROR",
                    detail=target_error or f"Target {target!r} resolved to None.",
                    hint="Run `pyfront check <target>` for full details.",
                )
            )
        else:
            try:
                app_client_file = getattr(app_obj, "client_file", None)
                if app_client_file:
                    _, files = collect_client_bundle(Path(app_client_file))
                    detail = f"{target} valid ({len(files)} client file(s))"
                elif getattr(app_obj, "pages", None):
                    _, files, _ = extract_single_file_client_bundle(app_obj)
                    detail = f"{target} valid single-file ({len(files)} client file(s))"
                else:
                    detail = (
                        f"{target} loaded (runtime={getattr(app_obj, 'runtime', 'unknown')})"
                    )
                checks.append(DoctorCheck(name="Target application", status="OK", detail=detail))
            except Exception as exc:  # noqa: BLE001
                checks.append(
                    DoctorCheck(
                        name="Target application",
                        status="ERROR",
                        detail=str(exc),
                        hint="Run `pyfront check <target>` for full details.",
                    )
                )

    # 8. Optional Playwright E2E tooling
    pw_spec = importlib.util.find_spec("playwright")
    uv_exe = shutil.which("uv")
    if pw_spec is not None:
        checks.append(
            DoctorCheck(
                name="Browser E2E tooling",
                status="OK",
                detail=f"playwright installed (uv={'found' if uv_exe else 'not in PATH'})",
            )
        )
    else:
        checks.append(
            DoctorCheck(
                name="Browser E2E tooling",
                status="WARN",
                detail="Optional Playwright dev dependency not installed",
                hint="Install dev dependencies (`uv sync --extra dev`) for browser profiling/tests",
            )
        )

    # 9. Overall provisioning readiness summary
    blocking = [c for c in checks if c.status == "ERROR"]
    if not blocking:
        checks.append(
            DoctorCheck(
                name="Provisioning readiness",
                status="OK",
                detail="All required project resources are verified and ready to run",
            )
        )
    else:
        checks.append(
            DoctorCheck(
                name="Provisioning readiness",
                status="ERROR",
                detail=(
                    f"{len(blocking)} blocking issue(s) must be resolved before startup"
                ),
                hint="Follow the suggested actions above (or run `pyfront setup`).",
            )
        )

    all_ok = all(c.status != "ERROR" for c in checks)
    return all_ok, checks


def format_doctor_report(checks: list[DoctorCheck]) -> str:
    lines = ["PyFront Doctor", ""]
    hints: list[str] = []
    for chk in checks:
        lines.append(f"[{chk.status}] {chk.name}: {chk.detail}")
        if chk.hint and chk.status in ("ERROR", "WARN"):
            hints.append(chk.hint)
    if hints:
        lines.append("")
        lines.append("Suggested action:")
        for h in dict.fromkeys(hints):
            lines.append(f"  {h}")
    return "\n".join(lines)


def doctor_as_json(ok: bool, checks: list[DoctorCheck]) -> dict[str, Any]:
    return {"ok": ok, "ready": ok, "checks": [asdict(c) for c in checks]}
