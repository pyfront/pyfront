"""Structured diagnostics engine powering `pyfront doctor`."""

from __future__ import annotations

import importlib
import importlib.util
import platform
import shutil
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from pyfront import __version__
from pyfront.browser_runtime.assets import (
    PYODIDE_VERSION,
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
from pyfront.deps.config import find_pyfront_toml, load_pyfront_toml
from pyfront.deps.resolver import load_lockfile, locked_import_names, resolve_client_dependencies


@dataclass(frozen=True, slots=True)
class DoctorCheck:
    name: str
    status: str  # "OK" | "WARN" | "ERROR"
    detail: str
    hint: str | None = None


def run_doctor(
    *,
    config_path: Path | None = None,
    pyodide_dir: str | Path | None = None,
    target: str | None = None,
) -> tuple[bool, list[DoctorCheck]]:
    """Run real environment, checksum, lockfile, cache, and boundary checks."""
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

    # 3. Pyodide runtime availability & SHA-256 integrity
    resolved = resolve_pyodide_dir(pyodide_dir)
    if resolved is None:
        checks.append(
            DoctorCheck(
                name="Pyodide runtime",
                status="ERROR",
                detail=f"Pyodide {PYODIDE_VERSION} assets not found locally",
                hint="Run `pyfront runtime fetch`",
            )
        )
        checks.append(
            DoctorCheck(
                name="Runtime checksums",
                status="WARN",
                detail="Skipped (Pyodide runtime not fetched yet)",
                hint="Run `pyfront runtime fetch`",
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
        sha_ok, errs = verify_pyodide_runtime(resolved)
        checks.append(
            DoctorCheck(
                name="Runtime checksums",
                status="OK" if sha_ok else "ERROR",
                detail=(
                    "All SHA-256 digests verified"
                    if sha_ok
                    else f"{len(errs)} verification error(s): {errs[0]}"
                ),
                hint=None if sha_ok else "Run `pyfront runtime fetch --force`",
            )
        )

    # 3b. Optional Three.js 3D runtime check
    resolved_three = resolve_three_dir()
    if resolved_three is None:
        checks.append(
            DoctorCheck(
                name="Three.js 3D runtime",
                status="WARN",
                detail=f"Optional Three.js {THREE_VERSION} assets not fetched",
                hint="Run `pyfront runtime fetch --three` if using pyfront.graphics3d",
            )
        )
    else:
        tok, terrs = verify_three_runtime(resolved_three)
        checks.append(
            DoctorCheck(
                name="Three.js 3D runtime",
                status="OK" if tok else "ERROR",
                detail=(
                    f"{THREE_VERSION} verified at {resolved_three}"
                    if tok
                    else f"{len(terrs)} verification error(s): {terrs[0]}"
                ),
                hint=None if tok else "Run `pyfront runtime fetch --three --force`",
            )
        )

    # 4. pyfront.toml & dependencies & lockfile
    eff_toml = config_path or find_pyfront_toml(Path.cwd())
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
            lock_path = cfg.project_dir / "pyfront.lock.json"
            if cfg.client.dependencies and not lock_path.is_file():
                checks.append(
                    DoctorCheck(
                        name="Dependency lockfile",
                        status="ERROR",
                        detail="pyfront.lock.json missing for declared [client].dependencies",
                        hint="Run `pyfront deps lock`",
                    )
                )
            elif lock_path.is_file():
                lock = load_lockfile(lock_path)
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
                                hint="Run `pyfront deps fetch`",
                            )
                        )
                    else:
                        diag = verify_client_packages(lock, cdir)
                        checks.append(
                            DoctorCheck(
                                name="Client dependency cache",
                                status="OK" if diag.ready else "ERROR",
                                detail=diag.format_summary().replace("\n", "; "),
                                hint=None if diag.ready else "Run `pyfront deps fetch`",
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

            # Optional boundary check if client_entry declared or target given
            if cfg.app.client_entry:
                entry = (cfg.project_dir / cfg.app.client_entry).resolve()
                allowed = (
                    locked_import_names(load_lockfile(lock_path))
                    if lock_path.is_file()
                    else (
                        locked_import_names(
                            resolve_client_dependencies(cfg, pyodide_dir=resolved)
                        )
                        if cfg.client.dependencies and resolved is not None
                        else None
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
        except Exception as exc:  # noqa: BLE001
            checks.append(
                DoctorCheck(
                    name="Project configuration",
                    status="ERROR",
                    detail=str(exc),
                    hint="Fix pyfront.toml syntax or server/client dependency separation.",
                )
            )

    # 5. Optional explicit import target check (`app:app`)
    if target:
        mod_name, attr_name = target.split(":", 1) if ":" in target else (target, "app")
        if "" not in sys.path:
            sys.path.insert(0, "")
        try:
            mod = importlib.import_module(mod_name)
            app_obj = getattr(mod, attr_name)
            if getattr(app_obj, "client_file", None):
                _, files = collect_client_bundle(Path(app_obj.client_file))
                detail = f"{target} valid ({len(files)} client file(s))"
            elif getattr(app_obj, "pages", None):
                _, files, _ = extract_single_file_client_bundle(app_obj)
                detail = f"{target} valid single-file ({len(files)} client file(s))"
            else:
                detail = f"{target} loaded (runtime={getattr(app_obj, 'runtime', 'unknown')})"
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

    # 6. Headless Playwright / browser E2E capability note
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
    return {"ok": ok, "checks": [asdict(c) for c in checks]}
