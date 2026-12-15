"""Central PyFront provisioning engine (planning and idempotent offline/online execution)."""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from pyfront.browser_runtime.assets import (
    PYODIDE_VERSION,
    THREE_VERSION,
    check_pyodide_cache,
    check_three_cache,
    default_three_cache_dir,
    default_user_cache_dir,
    fetch_pyodide_runtime,
    fetch_three_runtime,
)
from pyfront.browser_runtime.boundary import ExecutionBoundaryError
from pyfront.deps.cache import (
    default_package_cache_dir,
    fetch_client_packages,
    verify_client_packages,
)
from pyfront.deps.config import (
    AppSection,
    ClientDepsSection,
    DependencyConfigError,
    PyFrontConfig,
    RuntimeSection,
    ServerDepsSection,
    find_pyfront_toml,
    load_pyfront_toml,
)
from pyfront.deps.resolver import (
    IncompatiblePackageError,
    LockfileDriftError,
    LockfileError,
    PyFrontLock,
    resolve_or_load_lockfile,
)

from .detect import detect_app_features
from .host import check_host_dependencies
from .models import (
    DetectedFeatures,
    HostDependencyIssue,
    ProvisionMode,
    ProvisionOptions,
    ProvisionReport,
    ProvisionStepResult,
    ResourceState,
    ResourceStatus,
)


def _elapsed_ms(start_perf: float) -> float:
    return (time.perf_counter() - start_perf) * 1000.0


def _load_effective_config(
    project_dir: Path | str | None,
    *,
    config: PyFrontConfig | None,
    config_path: Path | str | None,
    app_obj: Any,
) -> tuple[PyFrontConfig, Path, Path | None]:
    if config is not None:
        eff_dir = (
            Path(project_dir).resolve() if project_dir is not None else config.project_dir.resolve()
        )
        return config, eff_dir, config.source_path

    if config_path is not None:
        resolved_cfg = Path(config_path).resolve()
        cfg = load_pyfront_toml(resolved_cfg)
        eff_dir = (
            Path(project_dir).resolve() if project_dir is not None else cfg.project_dir.resolve()
        )
        return cfg, eff_dir, resolved_cfg

    if project_dir is not None:
        eff_dir = Path(project_dir).resolve()
        candidate = eff_dir / "pyfront.toml"
        if candidate.is_file():
            return load_pyfront_toml(candidate), eff_dir, candidate.resolve()
        app_toml = getattr(app_obj, "pyfront_toml", None) if app_obj is not None else None
        if app_toml is not None:
            resolved_cfg = Path(app_toml).resolve()
            return load_pyfront_toml(resolved_cfg), eff_dir, resolved_cfg
        return (
            PyFrontConfig(
                app=AppSection(),
                runtime=RuntimeSection(),
                client=ClientDepsSection(),
                server=ServerDepsSection(),
                source_path=None,
            ),
            eff_dir,
            None,
        )

    eff_dir = Path.cwd().resolve()
    app_toml = getattr(app_obj, "pyfront_toml", None) if app_obj is not None else None
    found_toml = Path(app_toml).resolve() if app_toml is not None else find_pyfront_toml(eff_dir)
    if found_toml is not None:
        cfg = load_pyfront_toml(found_toml)
        return cfg, cfg.project_dir.resolve(), found_toml
    return (
        PyFrontConfig(
            app=AppSection(),
            runtime=RuntimeSection(),
            client=ClientDepsSection(),
            server=ServerDepsSection(),
            source_path=None,
        ),
        eff_dir,
        None,
    )


def _select_runtime_target(
    *,
    explicit_dir: Path | None,
    app_dir: Any,
    env_var: str,
    project_subdir: Path,
    user_cache_dir: Path,
    project_cache: bool,
) -> Path:
    """Resolve target directory honoring explicit, env, existing project cache, and user cache."""
    if explicit_dir is not None:
        return Path(explicit_dir).resolve()
    if app_dir is not None:
        return Path(app_dir).resolve()
    env_val = os.environ.get(env_var)
    if env_val:
        return Path(env_val).resolve()
    if project_cache:
        return project_subdir.resolve()
    if project_subdir.is_dir():
        return project_subdir.resolve()
    return user_cache_dir.resolve()


def _select_package_cache_dir(
    *,
    explicit_dir: Path | None,
    project_dir: Path,
    pyodide_version: str,
    project_cache: bool,
) -> Path:
    if explicit_dir is not None:
        return Path(explicit_dir).resolve()
    proj_pkg_dir = default_package_cache_dir(project_dir, pyodide_version=pyodide_version)
    if project_cache:
        return proj_pkg_dir
    if proj_pkg_dir.is_dir():
        return proj_pkg_dir
    return default_package_cache_dir(None, pyodide_version=pyodide_version)


def _resolve_three_need(
    cfg: PyFrontConfig,
    options: ProvisionOptions,
    features: DetectedFeatures,
) -> tuple[bool, str]:
    if options.three is True and cfg.runtime.three is False:
        return (
            True,
            "Three.js explicitly enabled via override (overrides [runtime].three = false).",
        )
    effective = options.three if options.three is not None else cfg.runtime.three
    if effective is True:
        return True, "Three.js explicitly enabled."
    if effective is False:
        return False, "Three.js explicitly disabled."
    return features.needs_three, features.three_reason


def _detect_project_features(
    cfg: PyFrontConfig,
    project_dir: Path,
    *,
    app_obj: Any,
    client_file: Path | str | None,
    client_files: Sequence[Path | str],
) -> DetectedFeatures:
    entry: Path | None = Path(client_file) if client_file is not None else None
    extras = [Path(p) for p in client_files]
    if entry is None and app_obj is None and cfg.app.client_entry:
        candidate = (project_dir / cfg.app.client_entry).resolve()
        if candidate.is_file():
            entry = candidate
    return detect_app_features(
        app_obj=app_obj,
        client_file=entry,
        client_files=extras,
    )


def _append_host_steps(
    host_issues: tuple[HostDependencyIssue, ...],
    *,
    strict: bool,
    steps: list[ProvisionStepResult],
    errors: list[str],
    remediations: list[str],
) -> None:
    if not host_issues:
        steps.append(
            ProvisionStepResult(
                step="host_dependencies",
                tag="check",
                message="Host Python dependencies (none declared)",
                ok=True,
            )
        )
        return

    bad = [h for h in host_issues if h.status != "ok"]
    if not bad:
        steps.append(
            ProvisionStepResult(
                step="host_dependencies",
                tag="check",
                message=f"Host Python dependencies ({len(host_issues)}/{len(host_issues)} OK)",
                ok=True,
            )
        )
        return

    for issue in bad:
        if issue.remediation and issue.remediation not in remediations:
            remediations.append(issue.remediation)
        if strict:
            errors.append(issue.message)
        steps.append(
            ProvisionStepResult(
                step=f"host:{issue.package}",
                tag="error" if strict else "warn",
                message=issue.message,
                ok=not strict,
                remediation=issue.remediation,
            )
        )


def plan_provisioning(
    project_dir: Path | str | None = None,
    *,
    config: PyFrontConfig | None = None,
    config_path: Path | str | None = None,
    app_obj: Any = None,
    client_file: Path | str | None = None,
    client_files: Sequence[Path | str] = (),
    options: ProvisionOptions | None = None,
) -> ProvisionReport:
    """Inspect configuration, caches, lockfile, and host deps without modifying anything."""
    start = time.perf_counter()
    opts = options or ProvisionOptions()
    steps: list[ProvisionStepResult] = []
    resources: list[ResourceStatus] = []
    errors: list[str] = []
    remediations: list[str] = []
    empty_features = DetectedFeatures(needs_three=False, three_reason="Inspection aborted.")

    try:
        cfg, eff_dir, cfg_src = _load_effective_config(
            project_dir, config=config, config_path=config_path, app_obj=app_obj
        )
        steps.append(
            ProvisionStepResult(
                step="config",
                tag="check",
                message=(
                    f"Project configuration ({cfg_src})"
                    if cfg_src is not None
                    else f"Project defaults ({eff_dir})"
                ),
            )
        )
    except (DependencyConfigError, FileNotFoundError, OSError) as exc:
        err = f"Configuration error: {exc}"
        hint = "Fix `pyfront.toml` syntax or configuration settings and retry."
        return ProvisionReport(
            ok=False,
            planned_only=True,
            mode=opts.mode,
            offline=opts.offline,
            project_dir=str(Path(project_dir or Path.cwd()).resolve()),
            config_path=str(config_path) if config_path else None,
            features=empty_features,
            resources=(),
            host_dependencies=(),
            steps=(ProvisionStepResult(step="config", tag="error", message=err, ok=False),),
            errors=(err,),
            remediations=(hint,),
            elapsed_ms=_elapsed_ms(start),
        )

    try:
        features = _detect_project_features(
            cfg,
            eff_dir,
            app_obj=app_obj,
            client_file=client_file,
            client_files=client_files,
        )
    except (ExecutionBoundaryError, FileNotFoundError, ValueError) as exc:
        err = f"Client inspection failed: {exc}"
        return ProvisionReport(
            ok=False,
            planned_only=True,
            mode=opts.mode,
            offline=opts.offline,
            project_dir=str(eff_dir),
            config_path=str(cfg_src) if cfg_src else None,
            features=empty_features,
            resources=(),
            host_dependencies=(),
            steps=(*steps, ProvisionStepResult(step="detect", tag="error", message=err, ok=False)),
            errors=(err,),
            remediations=("Fix client entry path or execution boundary error before retrying.",),
            elapsed_ms=_elapsed_ms(start),
        )

    need_three, three_reason = _resolve_three_need(cfg, opts, features)
    steps.append(ProvisionStepResult(step="detect", tag="check", message=three_reason))

    host_issues = check_host_dependencies(cfg.server.dependencies)
    _append_host_steps(
        host_issues,
        strict=opts.strict_host_deps,
        steps=steps,
        errors=errors,
        remediations=remediations,
    )

    pyodide_target = _select_runtime_target(
        explicit_dir=opts.pyodide_dir,
        app_dir=getattr(app_obj, "pyodide_dir", None) if app_obj else None,
        env_var="PYFRONT_PYODIDE_DIR",
        project_subdir=eff_dir / ".pyfront" / "runtime" / "pyodide" / cfg.runtime.version,
        user_cache_dir=default_user_cache_dir(),
        project_cache=opts.project_cache,
    )
    py_check = check_pyodide_cache(pyodide_target, full_verify=False)
    if py_check.valid and not opts.force:
        resources.append(
            ResourceStatus(
                name="pyodide",
                required=True,
                state=ResourceState.REUSED,
                version=PYODIDE_VERSION,
                path=str(pyodide_target),
                verified=True,
                verification_method=py_check.method,
                reused=True,
            )
        )
        steps.append(
            ProvisionStepResult(
                step="pyodide",
                tag="cache",
                message=f"Pyodide {PYODIDE_VERSION} cached ({py_check.method}) at {pyodide_target}",
            )
        )
    else:
        py_state = (
            ResourceState.CORRUPT
            if (pyodide_target.exists() and not py_check.valid)
            else ResourceState.MISSING
        )
        if py_check.valid and opts.force:
            py_state = ResourceState.READY
        py_remedy = f"Run `pyfront setup` (or `pyfront runtime fetch --dest {pyodide_target}`)."
        resources.append(
            ResourceStatus(
                name="pyodide",
                required=True,
                state=py_state,
                version=PYODIDE_VERSION,
                path=str(pyodide_target),
                verified=py_check.valid,
                verification_method=py_check.method if py_check.valid else "none",
                details=py_check.errors,
                remediation=None if (py_check.valid and opts.force) else py_remedy,
            )
        )
        if opts.offline and opts.force and opts.pyodide_archive is None:
            errors.append(
                f"Cannot combine --offline with --force for Pyodide {PYODIDE_VERSION} "
                "without a local archive."
            )
            remediations.append(py_remedy)
        elif opts.offline and not py_check.valid and opts.pyodide_archive is None:
            errors.append(f"Pyodide {PYODIDE_VERSION} missing or corrupt in offline mode.")
            remediations.append(py_remedy)
        elif not py_check.valid:
            remediations.append(py_remedy)
        steps.append(
            ProvisionStepResult(
                step="pyodide",
                tag="plan",
                message=(
                    f"Pyodide {PYODIDE_VERSION} will be re-downloaded (--force) at {pyodide_target}"
                    if (py_check.valid and opts.force)
                    else f"Pyodide {PYODIDE_VERSION} needs provisioning at {pyodide_target}"
                ),
                ok=not (opts.offline and not py_check.valid and opts.pyodide_archive is None),
            )
        )

    three_target = _select_runtime_target(
        explicit_dir=opts.three_dir,
        app_dir=getattr(app_obj, "three_dir", None) if app_obj else None,
        env_var="PYFRONT_THREE_DIR",
        project_subdir=eff_dir / ".pyfront" / "runtime" / "three" / THREE_VERSION,
        user_cache_dir=default_three_cache_dir(),
        project_cache=opts.project_cache,
    )
    if not need_three:
        resources.append(
            ResourceStatus(
                name="three",
                required=False,
                state=ResourceState.SKIPPED,
                version=THREE_VERSION,
                path=str(three_target),
                details=(three_reason,),
            )
        )
        steps.append(
            ProvisionStepResult(
                step="three",
                tag="skip",
                message=f"Three.js {THREE_VERSION} skipped ({three_reason})",
            )
        )
    else:
        t_check = check_three_cache(three_target, full_verify=False)
        if t_check.valid and not opts.force:
            resources.append(
                ResourceStatus(
                    name="three",
                    required=True,
                    state=ResourceState.REUSED,
                    version=THREE_VERSION,
                    path=str(three_target),
                    verified=True,
                    verification_method=t_check.method,
                    reused=True,
                )
            )
            steps.append(
                ProvisionStepResult(
                    step="three",
                    tag="cache",
                    message=f"Three.js {THREE_VERSION} cached ({t_check.method}) at {three_target}",
                )
            )
        else:
            t_state = (
                ResourceState.CORRUPT
                if (three_target.exists() and not t_check.valid)
                else ResourceState.MISSING
            )
            if t_check.valid and opts.force:
                t_state = ResourceState.READY
            t_remedy = (
                f"Run `pyfront setup --with-three` "
                f"(or `pyfront runtime fetch --three --dest {three_target}`)."
            )
            resources.append(
                ResourceStatus(
                    name="three",
                    required=True,
                    state=t_state,
                    version=THREE_VERSION,
                    path=str(three_target),
                    verified=t_check.valid,
                    verification_method=t_check.method if t_check.valid else "none",
                    details=t_check.errors,
                    remediation=None if (t_check.valid and opts.force) else t_remedy,
                )
            )
            if opts.offline and opts.force and opts.three_archive is None:
                errors.append(
                    f"Cannot combine --offline with --force for Three.js {THREE_VERSION} "
                    "without a local archive."
                )
                remediations.append(t_remedy)
            elif opts.offline and not t_check.valid and opts.three_archive is None:
                errors.append(f"Three.js {THREE_VERSION} missing or corrupt in offline mode.")
                remediations.append(t_remedy)
            elif not t_check.valid:
                remediations.append(t_remedy)
            steps.append(
                ProvisionStepResult(
                    step="three",
                    tag="plan",
                    message=(
                        f"Three.js {THREE_VERSION} needs provisioning at {three_target}"
                    ),
                    ok=not (opts.offline and not t_check.valid and opts.three_archive is None),
                )
            )

    lock_path = eff_dir / "pyfront.lock.json"
    eff_wheelhouse = opts.wheelhouse_dir or (
        (eff_dir / cfg.client.wheelhouse).resolve() if cfg.client.wheelhouse else None
    )
    lock_obj: PyFrontLock | None = None
    try:
        lock_obj, freshness, _ = resolve_or_load_lockfile(
            cfg,
            lock_path,
            mode=str(opts.mode),  # type: ignore[arg-type]
            pyodide_dir=pyodide_target,
            wheelhouse_dir=eff_wheelhouse,
            write_new=False,
        )
    except LockfileDriftError as exc:
        hint = "Run `pyfront deps lock` to regenerate `pyfront.lock.json` cleanly."
        errors.append(str(exc))
        remediations.append(hint)
        resources.append(
            ResourceStatus(
                name="lockfile",
                required=True,
                state=ResourceState.DRIFT,
                path=str(lock_path),
                details=exc.freshness.reasons if exc.freshness else (),
                remediation=hint,
            )
        )
        steps.append(
            ProvisionStepResult(
                step="lockfile",
                tag="error",
                message=str(exc),
                ok=False,
                remediation=hint,
            )
        )
    except (LockfileError, IncompatiblePackageError) as exc:
        hint = "Run `pyfront deps lock` to create a valid `pyfront.lock.json`."
        errors.append(str(exc))
        remediations.append(hint)
        resources.append(
            ResourceStatus(
                name="lockfile",
                required=True,
                state=ResourceState.MISSING if not lock_path.is_file() else ResourceState.CORRUPT,
                path=str(lock_path),
                remediation=hint,
            )
        )
        steps.append(
            ProvisionStepResult(
                step="lockfile",
                tag="error",
                message=str(exc),
                ok=False,
                remediation=hint,
            )
        )
    else:
        if lock_obj is not None:
            resources.append(
                ResourceStatus(
                    name="lockfile",
                    required=True,
                    state=ResourceState.REUSED,
                    version=lock_obj.pyodide_version,
                    path=str(lock_path),
                    verified=True,
                    verification_method="lockfile",
                    reused=True,
                    details=freshness.reasons if freshness else (),
                )
            )
            steps.append(
                ProvisionStepResult(
                    step="lockfile",
                    tag="check",
                    message=f"Lockfile valid ({len(lock_obj.packages)} locked package(s))",
                )
            )
        elif cfg.client.dependencies:
            resources.append(
                ResourceStatus(
                    name="lockfile",
                    required=True,
                    state=ResourceState.MISSING,
                    path=str(lock_path),
                    remediation="Lockfile will be resolved and written on provision.",
                )
            )
            steps.append(
                ProvisionStepResult(
                    step="lockfile",
                    tag="plan",
                    message=f"Lockfile needs resolution for {len(cfg.client.dependencies)} dep(s)",
                )
            )
        else:
            resources.append(
                ResourceStatus(
                    name="lockfile",
                    required=False,
                    state=ResourceState.SKIPPED,
                    path=str(lock_path),
                )
            )
            steps.append(
                ProvisionStepResult(
                    step="lockfile",
                    tag="skip",
                    message="Lockfile skipped (no [client].dependencies)",
                )
            )

    if lock_obj is not None and lock_obj.packages:
        pkg_dir = _select_package_cache_dir(
            explicit_dir=opts.package_cache_dir,
            project_dir=eff_dir,
            pyodide_version=lock_obj.pyodide_version,
            project_cache=opts.project_cache,
        )
        pkg_diag = verify_client_packages(lock_obj, pkg_dir)
        if pkg_diag.ready and not opts.force:
            resources.append(
                ResourceStatus(
                    name="client_packages",
                    required=True,
                    state=ResourceState.REUSED,
                    version=lock_obj.pyodide_version,
                    path=str(pkg_dir),
                    verified=True,
                    verification_method="sha256",
                    reused=True,
                )
            )
            steps.append(
                ProvisionStepResult(
                    step="client_packages",
                    tag="cache",
                    message=(
                        f"Client packages ({pkg_diag.cached_ok}/{pkg_diag.total_locked}) "
                        f"verified at {pkg_dir}"
                    ),
                )
            )
        else:
            p_state = ResourceState.CORRUPT if pkg_diag.corrupt else ResourceState.MISSING
            if pkg_diag.ready and opts.force:
                p_state = ResourceState.READY
            p_remedy = "Run `pyfront setup` (or `pyfront deps fetch` / `--wheelhouse`)."
            resources.append(
                ResourceStatus(
                    name="client_packages",
                    required=True,
                    state=p_state,
                    version=lock_obj.pyodide_version,
                    path=str(pkg_dir),
                    details=(*pkg_diag.missing, *pkg_diag.corrupt),
                    remediation=p_remedy,
                )
            )
            if opts.offline and opts.force and eff_wheelhouse is None:
                errors.append(
                    "Cannot combine --offline with --force for client packages "
                    "without a local wheelhouse."
                )
                remediations.append(p_remedy)
            elif opts.offline and not pkg_diag.ready and eff_wheelhouse is None:
                errors.append(
                    "Client wheels missing or corrupt in offline mode: "
                    + ", ".join((*pkg_diag.missing, *pkg_diag.corrupt))
                )
                remediations.append(p_remedy)
            elif not pkg_diag.ready:
                remediations.append(p_remedy)
            steps.append(
                ProvisionStepResult(
                    step="client_packages",
                    tag="plan",
                    message=(
                        f"Client packages need provisioning ({pkg_diag.cached_ok}/"
                        f"{pkg_diag.total_locked} cached at {pkg_dir})"
                    ),
                    ok=not (opts.offline and not pkg_diag.ready and eff_wheelhouse is None),
                )
            )
    elif cfg.client.dependencies and lock_obj is None:
        pkg_dir = _select_package_cache_dir(
            explicit_dir=opts.package_cache_dir,
            project_dir=eff_dir,
            pyodide_version=cfg.runtime.version,
            project_cache=opts.project_cache,
        )
        resources.append(
            ResourceStatus(
                name="client_packages",
                required=True,
                state=ResourceState.MISSING,
                version=cfg.runtime.version,
                path=str(pkg_dir),
            )
        )
        steps.append(
            ProvisionStepResult(
                step="client_packages",
                tag="plan",
                message=f"Client packages pending lock resolution -> {pkg_dir}",
            )
        )
    else:
        resources.append(
            ResourceStatus(
                name="client_packages",
                required=False,
                state=ResourceState.SKIPPED,
                version=cfg.runtime.version,
            )
        )
        steps.append(
            ProvisionStepResult(
                step="client_packages",
                tag="skip",
                message="Client packages skipped (none declared)",
            )
        )

    return ProvisionReport(
        ok=len(errors) == 0,
        planned_only=True,
        mode=opts.mode,
        offline=opts.offline,
        project_dir=str(eff_dir),
        config_path=str(cfg_src) if cfg_src else None,
        features=features,
        resources=tuple(resources),
        host_dependencies=host_issues,
        steps=tuple(steps),
        errors=tuple(errors),
        remediations=tuple(dict.fromkeys(remediations)),
        elapsed_ms=_elapsed_ms(start),
    )


def provision_project(
    project_dir: Path | str | None = None,
    *,
    config: PyFrontConfig | None = None,
    config_path: Path | str | None = None,
    app_obj: Any = None,
    client_file: Path | str | None = None,
    client_files: Sequence[Path | str] = (),
    options: ProvisionOptions | None = None,
    progress_cb: Callable[[str], None] | None = None,
) -> ProvisionReport:
    """Provision and verify all required runtime assets and browser dependencies."""
    start = time.perf_counter()
    opts = options or ProvisionOptions()
    log = progress_cb or (lambda _msg: None)
    steps: list[ProvisionStepResult] = []
    resources: list[ResourceStatus] = []
    errors: list[str] = []
    remediations: list[str] = []
    empty_features = DetectedFeatures(needs_three=False, three_reason="Provisioning aborted.")

    try:
        cfg, eff_dir, cfg_src = _load_effective_config(
            project_dir, config=config, config_path=config_path, app_obj=app_obj
        )
        steps.append(
            ProvisionStepResult(
                step="config",
                tag="check",
                message=(
                    f"Project configuration ({cfg_src})"
                    if cfg_src is not None
                    else f"Project defaults ({eff_dir})"
                ),
            )
        )
    except (DependencyConfigError, FileNotFoundError, OSError) as exc:
        err = f"Configuration error: {exc}"
        hint = "Fix `pyfront.toml` syntax or configuration settings and retry."
        return ProvisionReport(
            ok=False,
            planned_only=False,
            mode=opts.mode,
            offline=opts.offline,
            project_dir=str(Path(project_dir or Path.cwd()).resolve()),
            config_path=str(config_path) if config_path else None,
            features=empty_features,
            resources=(),
            host_dependencies=(),
            steps=(ProvisionStepResult(step="config", tag="error", message=err, ok=False),),
            errors=(err,),
            remediations=(hint,),
            elapsed_ms=_elapsed_ms(start),
        )

    try:
        features = _detect_project_features(
            cfg,
            eff_dir,
            app_obj=app_obj,
            client_file=client_file,
            client_files=client_files,
        )
    except (ExecutionBoundaryError, FileNotFoundError, ValueError) as exc:
        err = f"Client inspection failed: {exc}"
        return ProvisionReport(
            ok=False,
            planned_only=False,
            mode=opts.mode,
            offline=opts.offline,
            project_dir=str(eff_dir),
            config_path=str(cfg_src) if cfg_src else None,
            features=empty_features,
            resources=(),
            host_dependencies=(),
            steps=(*steps, ProvisionStepResult(step="detect", tag="error", message=err, ok=False)),
            errors=(err,),
            remediations=("Fix client entry path or execution boundary error before retrying.",),
            elapsed_ms=_elapsed_ms(start),
        )

    need_three, three_reason = _resolve_three_need(cfg, opts, features)
    steps.append(ProvisionStepResult(step="detect", tag="check", message=three_reason))

    host_issues = check_host_dependencies(cfg.server.dependencies)
    _append_host_steps(
        host_issues,
        strict=opts.strict_host_deps,
        steps=steps,
        errors=errors,
        remediations=remediations,
    )

    # 1. Provision / verify Pyodide runtime
    pyodide_target = _select_runtime_target(
        explicit_dir=opts.pyodide_dir,
        app_dir=getattr(app_obj, "pyodide_dir", None) if app_obj else None,
        env_var="PYFRONT_PYODIDE_DIR",
        project_subdir=eff_dir / ".pyfront" / "runtime" / "pyodide" / cfg.runtime.version,
        user_cache_dir=default_user_cache_dir(),
        project_cache=opts.project_cache,
    )
    py_ready = False
    py_step_start = time.perf_counter()
    py_check = check_pyodide_cache(pyodide_target, full_verify=False) if not opts.force else None
    if py_check is not None and py_check.valid:
        py_ready = True
        resources.append(
            ResourceStatus(
                name="pyodide",
                required=True,
                state=ResourceState.REUSED,
                version=PYODIDE_VERSION,
                path=str(pyodide_target),
                verified=True,
                verification_method=py_check.method,
                reused=True,
            )
        )
        steps.append(
            ProvisionStepResult(
                step="pyodide",
                tag="cache",
                message=f"Pyodide {PYODIDE_VERSION} already available ({py_check.method})",
                elapsed_ms=_elapsed_ms(py_step_start),
            )
        )
    elif opts.offline and opts.pyodide_archive is None:
        hint = "Run `pyfront setup` while online, or supply an offline Pyodide archive."
        if opts.force:
            err_msg = (
                f"Cannot --force re-download Pyodide {PYODIDE_VERSION} in --offline mode "
                f"without a local archive."
            )
        else:
            err_msg = (
                f"Pyodide {PYODIDE_VERSION} missing or invalid in offline mode "
                f"at {pyodide_target}."
            )
        errors.append(err_msg)
        remediations.append(hint)
        recheck = check_pyodide_cache(pyodide_target, full_verify=True)
        resources.append(
            ResourceStatus(
                name="pyodide",
                required=True,
                state=ResourceState.CORRUPT if pyodide_target.exists() else ResourceState.MISSING,
                version=PYODIDE_VERSION,
                path=str(pyodide_target),
                verified=False,
                verification_method=recheck.method,
                details=recheck.errors,
                remediation=hint,
            )
        )
        steps.append(
            ProvisionStepResult(
                step="pyodide",
                tag="error",
                message=err_msg,
                ok=False,
                elapsed_ms=_elapsed_ms(py_step_start),
                remediation=hint,
            )
        )
    else:
        try:
            kwargs: dict[str, Any] = {
                "dest": pyodide_target,
                "from_archive": opts.pyodide_archive,
                "force": opts.force,
                "verify_tarball_sha512": opts.verify_tarball_sha512,
                "progress_cb": log,
                "lock_timeout": opts.lock_timeout_seconds,
            }
            if opts.pyodide_source_url is not None:
                kwargs["source_url"] = opts.pyodide_source_url
            out_dir = fetch_pyodide_runtime(**kwargs)
            py_ready = True
            resources.append(
                ResourceStatus(
                    name="pyodide",
                    required=True,
                    state=ResourceState.DOWNLOADED,
                    version=PYODIDE_VERSION,
                    path=str(out_dir),
                    verified=True,
                    verification_method="sha256",
                    downloaded=True,
                )
            )
            steps.append(
                ProvisionStepResult(
                    step="pyodide",
                    tag="download",
                    message=f"Pyodide {PYODIDE_VERSION} downloaded and verified at {out_dir}",
                    elapsed_ms=_elapsed_ms(py_step_start),
                )
            )
        except Exception as exc:  # noqa: BLE001
            hint = "Check network connectivity or retry with `pyfront runtime fetch --force`."
            err_msg = f"Pyodide provisioning failed: {exc}"
            errors.append(err_msg)
            remediations.append(hint)
            resources.append(
                ResourceStatus(
                    name="pyodide",
                    required=True,
                    state=ResourceState.FAILED,
                    version=PYODIDE_VERSION,
                    path=str(pyodide_target),
                    details=(str(exc),),
                    remediation=hint,
                )
            )
            steps.append(
                ProvisionStepResult(
                    step="pyodide",
                    tag="error",
                    message=err_msg,
                    ok=False,
                    elapsed_ms=_elapsed_ms(py_step_start),
                    remediation=hint,
                )
            )

    # 2. Provision / verify optional Three.js runtime
    three_target = _select_runtime_target(
        explicit_dir=opts.three_dir,
        app_dir=getattr(app_obj, "three_dir", None) if app_obj else None,
        env_var="PYFRONT_THREE_DIR",
        project_subdir=eff_dir / ".pyfront" / "runtime" / "three" / THREE_VERSION,
        user_cache_dir=default_three_cache_dir(),
        project_cache=opts.project_cache,
    )
    if not need_three:
        resources.append(
            ResourceStatus(
                name="three",
                required=False,
                state=ResourceState.SKIPPED,
                version=THREE_VERSION,
                path=str(three_target),
                details=(three_reason,),
            )
        )
        steps.append(
            ProvisionStepResult(
                step="three",
                tag="skip",
                message=f"Three.js {THREE_VERSION} skipped ({three_reason})",
            )
        )
    else:
        t_step_start = time.perf_counter()
        t_check = check_three_cache(three_target, full_verify=False) if not opts.force else None
        if t_check is not None and t_check.valid:
            resources.append(
                ResourceStatus(
                    name="three",
                    required=True,
                    state=ResourceState.REUSED,
                    version=THREE_VERSION,
                    path=str(three_target),
                    verified=True,
                    verification_method=t_check.method,
                    reused=True,
                )
            )
            steps.append(
                ProvisionStepResult(
                    step="three",
                    tag="cache",
                    message=f"Three.js {THREE_VERSION} already available ({t_check.method})",
                    elapsed_ms=_elapsed_ms(t_step_start),
                )
            )
        elif opts.offline and opts.three_archive is None:
            hint = (
                "Run `pyfront setup --with-three` while online, or supply a local archive."
            )
            if opts.force:
                err_msg = (
                    f"Cannot --force re-download Three.js {THREE_VERSION} in --offline mode "
                    f"without a local archive."
                )
            else:
                err_msg = (
                    f"Three.js {THREE_VERSION} missing or invalid in offline mode "
                    f"at {three_target}."
                )
            errors.append(err_msg)
            remediations.append(hint)
            recheck = check_three_cache(three_target, full_verify=True)
            resources.append(
                ResourceStatus(
                    name="three",
                    required=True,
                    state=ResourceState.CORRUPT if three_target.exists() else ResourceState.MISSING,
                    version=THREE_VERSION,
                    path=str(three_target),
                    verified=False,
                    verification_method=recheck.method,
                    details=recheck.errors,
                    remediation=hint,
                )
            )
            steps.append(
                ProvisionStepResult(
                    step="three",
                    tag="error",
                    message=err_msg,
                    ok=False,
                    elapsed_ms=_elapsed_ms(t_step_start),
                    remediation=hint,
                )
            )
        else:
            try:
                t_kwargs: dict[str, Any] = {
                    "dest": three_target,
                    "from_archive": opts.three_archive,
                    "force": opts.force,
                    "verify_tarball_sha512": opts.verify_tarball_sha512,
                    "progress_cb": log,
                    "lock_timeout": opts.lock_timeout_seconds,
                }
                if opts.three_source_url is not None:
                    t_kwargs["source_url"] = opts.three_source_url
                out_three = fetch_three_runtime(**t_kwargs)
                resources.append(
                    ResourceStatus(
                        name="three",
                        required=True,
                        state=ResourceState.DOWNLOADED,
                        version=THREE_VERSION,
                        path=str(out_three),
                        verified=True,
                        verification_method="sha256",
                        downloaded=True,
                    )
                )
                steps.append(
                    ProvisionStepResult(
                        step="three",
                        tag="download",
                        message=f"Three.js {THREE_VERSION} downloaded and verified at {out_three}",
                        elapsed_ms=_elapsed_ms(t_step_start),
                    )
                )
            except Exception as exc:  # noqa: BLE001
                hint = "Check connectivity or retry with `pyfront runtime fetch --three --force`."
                err_msg = f"Three.js provisioning failed: {exc}"
                errors.append(err_msg)
                remediations.append(hint)
                resources.append(
                    ResourceStatus(
                        name="three",
                        required=True,
                        state=ResourceState.FAILED,
                        version=THREE_VERSION,
                        path=str(three_target),
                        details=(str(exc),),
                        remediation=hint,
                    )
                )
                steps.append(
                    ProvisionStepResult(
                        step="three",
                        tag="error",
                        message=err_msg,
                        ok=False,
                        elapsed_ms=_elapsed_ms(t_step_start),
                        remediation=hint,
                    )
                )

    # 3. Lockfile resolution / validation & browser wheel provisioning
    lock_path = eff_dir / "pyfront.lock.json"
    eff_wheelhouse = opts.wheelhouse_dir or (
        (eff_dir / cfg.client.wheelhouse).resolve() if cfg.client.wheelhouse else None
    )
    lock_obj: PyFrontLock | None = None
    lock_step_start = time.perf_counter()

    if (
        not py_ready
        and cfg.client.dependencies
        and not lock_path.is_file()
        and opts.mode == ProvisionMode.AUTO
    ):
        err_msg = "Cannot resolve browser dependencies without a verified Pyodide runtime."
        hint = (
            "Ensure Pyodide runtime provisioning succeeds, or supply an existing pyfront.lock.json."
        )
        errors.append(err_msg)
        remediations.append(hint)
        resources.append(
            ResourceStatus(
                name="lockfile",
                required=True,
                state=ResourceState.MISSING,
                path=str(lock_path),
                remediation=hint,
            )
        )
        steps.append(
            ProvisionStepResult(
                step="lockfile",
                tag="error",
                message=err_msg,
                ok=False,
                elapsed_ms=_elapsed_ms(lock_step_start),
                remediation=hint,
            )
        )
    else:
        try:
            lock_obj, freshness, wrote_lock = resolve_or_load_lockfile(
                cfg,
                lock_path,
                mode=str(opts.mode),  # type: ignore[arg-type]
                pyodide_dir=pyodide_target,
                wheelhouse_dir=eff_wheelhouse,
                write_new=True,
                lock_timeout=opts.lock_timeout_seconds,
            )
        except LockfileDriftError as exc:
            hint = "Run `pyfront deps lock` to regenerate `pyfront.lock.json` explicitly."
            errors.append(str(exc))
            remediations.append(hint)
            resources.append(
                ResourceStatus(
                    name="lockfile",
                    required=True,
                    state=ResourceState.DRIFT,
                    path=str(lock_path),
                    details=exc.freshness.reasons if exc.freshness else (),
                    remediation=hint,
                )
            )
            steps.append(
                ProvisionStepResult(
                    step="lockfile",
                    tag="error",
                    message=str(exc),
                    ok=False,
                    elapsed_ms=_elapsed_ms(lock_step_start),
                    remediation=hint,
                )
            )
        except (LockfileError, IncompatiblePackageError) as exc:
            hint = "Run `pyfront deps lock` or verify `[client].dependencies` in pyfront.toml."
            errors.append(str(exc))
            remediations.append(hint)
            lock_state = (
                ResourceState.MISSING if not lock_path.is_file() else ResourceState.FAILED
            )
            resources.append(
                ResourceStatus(
                    name="lockfile",
                    required=True,
                    state=lock_state,
                    path=str(lock_path),
                    details=(str(exc),),
                    remediation=hint,
                )
            )
            steps.append(
                ProvisionStepResult(
                    step="lockfile",
                    tag="error",
                    message=str(exc),
                    ok=False,
                    elapsed_ms=_elapsed_ms(lock_step_start),
                    remediation=hint,
                )
            )
        else:
            if lock_obj is None:
                resources.append(
                    ResourceStatus(
                        name="lockfile",
                        required=False,
                        state=ResourceState.SKIPPED,
                        path=str(lock_path),
                    )
                )
                steps.append(
                    ProvisionStepResult(
                        step="lockfile",
                        tag="skip",
                        message="Lockfile skipped (no [client].dependencies)",
                        elapsed_ms=_elapsed_ms(lock_step_start),
                    )
                )
            else:
                resources.append(
                    ResourceStatus(
                        name="lockfile",
                        required=True,
                        state=ResourceState.READY if wrote_lock else ResourceState.REUSED,
                        version=lock_obj.pyodide_version,
                        path=str(lock_path),
                        verified=True,
                        verification_method="lockfile",
                        reused=not wrote_lock,
                        details=freshness.reasons if freshness else (),
                    )
                )
                steps.append(
                    ProvisionStepResult(
                        step="lockfile",
                        tag="verify" if wrote_lock else "cache",
                        message=(
                            f"Resolved and locked {len(lock_obj.packages)} browser package(s)"
                            if wrote_lock
                            else f"Lockfile verified ({len(lock_obj.packages)} package(s))"
                        ),
                        elapsed_ms=_elapsed_ms(lock_step_start),
                    )
                )

    if lock_obj is not None and lock_obj.packages:
        pkg_step_start = time.perf_counter()
        pkg_dir = _select_package_cache_dir(
            explicit_dir=opts.package_cache_dir,
            project_dir=eff_dir,
            pyodide_version=lock_obj.pyodide_version,
            project_cache=opts.project_cache,
        )
        existing_diag = verify_client_packages(lock_obj, pkg_dir) if not opts.force else None
        if existing_diag is not None and existing_diag.ready:
            resources.append(
                ResourceStatus(
                    name="client_packages",
                    required=True,
                    state=ResourceState.REUSED,
                    version=lock_obj.pyodide_version,
                    path=str(pkg_dir),
                    verified=True,
                    verification_method="sha256",
                    reused=True,
                )
            )
            steps.append(
                ProvisionStepResult(
                    step="client_packages",
                    tag="cache",
                    message=(
                        f"Client packages ({existing_diag.cached_ok}/{existing_diag.total_locked}) "
                        f"reused at {pkg_dir}"
                    ),
                    elapsed_ms=_elapsed_ms(pkg_step_start),
                )
            )
        else:
            try:
                out_pkg_dir = fetch_client_packages(
                    lock_obj,
                    dest_dir=pkg_dir,
                    from_wheelhouse=eff_wheelhouse,
                    allow_network=not opts.offline,
                    pyodide_package_base_url=opts.pyodide_package_base_url,
                    force=opts.force,
                    progress_cb=log,
                    lock_timeout=opts.lock_timeout_seconds,
                )
                post_diag = verify_client_packages(lock_obj, out_pkg_dir)
                if not post_diag.ready:
                    raise RuntimeError(
                        "Package verification failed after fetch: " + post_diag.format_summary()
                    )
                resources.append(
                    ResourceStatus(
                        name="client_packages",
                        required=True,
                        state=ResourceState.DOWNLOADED,
                        version=lock_obj.pyodide_version,
                        path=str(out_pkg_dir),
                        verified=True,
                        verification_method="sha256",
                        downloaded=True,
                    )
                )
                steps.append(
                    ProvisionStepResult(
                        step="client_packages",
                        tag="download",
                        message=(
                            f"Browser packages ({post_diag.cached_ok}/{post_diag.total_locked}) "
                            f"downloaded and SHA-256 verified at {out_pkg_dir}"
                        ),
                        elapsed_ms=_elapsed_ms(pkg_step_start),
                    )
                )
            except Exception as exc:  # noqa: BLE001
                hint = (
                    "Run `pyfront deps fetch` while online, "
                    "or supply `--wheelhouse` in offline mode."
                )
                err_msg = f"Client package provisioning failed: {exc}"
                errors.append(err_msg)
                remediations.append(hint)
                resources.append(
                    ResourceStatus(
                        name="client_packages",
                        required=True,
                        state=ResourceState.FAILED,
                        version=lock_obj.pyodide_version,
                        path=str(pkg_dir),
                        details=(str(exc),),
                        remediation=hint,
                    )
                )
                steps.append(
                    ProvisionStepResult(
                        step="client_packages",
                        tag="error",
                        message=err_msg,
                        ok=False,
                        elapsed_ms=_elapsed_ms(pkg_step_start),
                        remediation=hint,
                    )
                )
    elif cfg.client.dependencies:
        resources.append(
            ResourceStatus(
                name="client_packages",
                required=True,
                state=ResourceState.MISSING,
                version=cfg.runtime.version,
                details=("Lockfile unavailable or out of date.",),
            )
        )
        steps.append(
            ProvisionStepResult(
                step="client_packages",
                tag="error",
                message="Client packages cannot be verified without a valid lockfile",
                ok=False,
            )
        )
    else:
        resources.append(
            ResourceStatus(
                name="client_packages",
                required=False,
                state=ResourceState.SKIPPED,
                version=cfg.runtime.version,
            )
        )
        steps.append(
            ProvisionStepResult(
                step="client_packages",
                tag="skip",
                message="Client packages skipped (none required)",
            )
        )

    ok = len(errors) == 0
    if ok:
        steps.append(
            ProvisionStepResult(
                step="complete",
                tag="ready",
                message="Required resources prepared",
                ok=True,
            )
        )

    return ProvisionReport(
        ok=ok,
        planned_only=False,
        mode=opts.mode,
        offline=opts.offline,
        project_dir=str(eff_dir),
        config_path=str(cfg_src) if cfg_src else None,
        features=features,
        resources=tuple(resources),
        host_dependencies=host_issues,
        steps=tuple(steps),
        errors=tuple(errors),
        remediations=tuple(dict.fromkeys(remediations)),
        elapsed_ms=_elapsed_ms(start),
    )
