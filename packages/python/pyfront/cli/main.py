"""Minimal Phase 1 CLI for PyFront (`pyfront dev`, `pyfront info`)."""

from __future__ import annotations

import argparse
import importlib
import json
import os
import platform
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import uvicorn

from pyfront import __version__
from pyfront.browser_runtime.assets import (
    PYODIDE_VERSION,
    THREE_VERSION,
    default_three_cache_dir,
    default_user_cache_dir,
    fetch_pyodide_runtime,
    fetch_three_runtime,
    resolve_pyodide_dir,
    resolve_three_dir,
    verify_pyodide_runtime,
    verify_three_runtime,
)
from pyfront.browser_runtime.boundary import collect_client_bundle
from pyfront.browser_runtime.single_file import extract_single_file_client_bundle
from pyfront.cli.doctor import doctor_as_json, format_doctor_report, run_doctor
from pyfront.cli.profiler import format_profile_report, profile_app
from pyfront.cli.templates import TEMPLATE_NAMES, build_template
from pyfront.deps.cache import (
    default_package_cache_dir,
    fetch_client_packages,
    verify_client_packages,
)
from pyfront.deps.config import find_pyfront_toml, load_pyfront_toml
from pyfront.deps.resolver import (
    load_lockfile,
    locked_import_names,
    resolve_client_dependencies,
    write_lockfile,
)
from pyfront.provisioning import (
    ProvisionMode,
    ProvisionOptions,
    ProvisionReport,
    ResourceState,
    format_cli_provision_output,
    format_host_dependency_failure,
    plan_provisioning,
    provision_project,
)


def _load_target(target: str) -> tuple[str, str]:
    if ":" not in target:
        return target, "app"
    mod, attr = target.split(":", 1)
    return mod, attr


def _cmd_create(app_name: str, *, force: bool = False, template: str = "minimal") -> int:
    dest = Path(app_name).resolve()
    if dest.exists() and any(dest.iterdir()) and not force:
        print(f"Target directory already exists and is not empty: {dest}", file=sys.stderr)
        return 1
    dest.mkdir(parents=True, exist_ok=True)
    slug = dest.name.lower().replace(" ", "_") or "pyfront_app"
    title = dest.name.replace("-", " ").replace("_", " ").title() or "PyFront App"
    tpl = build_template(slug, title, template=template)

    (dest / "client").mkdir(exist_ok=True)
    (dest / "assets").mkdir(exist_ok=True)
    (dest / "pyproject.toml").write_text(tpl.pyproject_toml, encoding="utf-8")
    (dest / "pyfront.toml").write_text(tpl.pyfront_toml, encoding="utf-8")
    (dest / "app.py").write_text(tpl.app_py, encoding="utf-8")
    (dest / "client" / "main.py").write_text(tpl.client_main_py, encoding="utf-8")
    (dest / "README.md").write_text(tpl.readme_md, encoding="utf-8")
    (dest / ".gitignore").write_text(tpl.gitignore, encoding="utf-8")

    print(f"Created PyFront project ({template}) at {dest}")
    print("Next steps:")
    print(f"  cd {app_name}")
    print("  pyfront dev app:app")
    return 0


def _cmd_check(target: str) -> int:
    as_path = Path(target)
    if as_path.suffix == ".py" and as_path.exists():
        try:
            entry_mod, files = collect_client_bundle(as_path)
        except Exception as exc:  # noqa: BLE001
            print(f"Boundary check FAILED: {exc}", file=sys.stderr)
            return 1
        print(f"Client bundle OK: entry={entry_mod} ({len(files)} file(s))")
        for rel in sorted(files):
            print(f"  - {rel}")
        return 0

    mod_name, attr_name = _load_target(target)
    if "" not in sys.path:
        sys.path.insert(0, "")
    try:
        mod = importlib.import_module(mod_name)
        app_obj = getattr(mod, attr_name)
    except Exception as exc:  # noqa: BLE001
        print(f"Import check FAILED for {target!r}: {exc}", file=sys.stderr)
        return 1

    client_entry = getattr(app_obj, "client_file", None)
    if client_entry is not None:
        toml_p = getattr(app_obj, "pyfront_toml", None) or find_pyfront_toml(
            Path(client_entry).parent
        )
        allowed_pkgs: tuple[str, ...] | None = None
        if toml_p is not None:
            try:
                cfg = load_pyfront_toml(Path(toml_p))
                lfile = cfg.project_dir / "pyfront.lock.json"
                if lfile.is_file():
                    allowed_pkgs = locked_import_names(load_lockfile(lfile))
                elif cfg.client.dependencies:
                    lock = resolve_client_dependencies(
                        cfg, pyodide_dir=getattr(app_obj, "pyodide_dir", None)
                    )
                    allowed_pkgs = locked_import_names(lock)
                else:
                    allowed_pkgs = ()
            except Exception as exc:  # noqa: BLE001
                print(f"Dependency check FAILED: {exc}", file=sys.stderr)
                return 1
        try:
            entry_mod, files = collect_client_bundle(
                Path(client_entry),
                extra_files=getattr(app_obj, "client_files", ()),
                allowed_packages=allowed_pkgs,
            )
        except Exception as exc:  # noqa: BLE001
            print(f"Client boundary check FAILED: {exc}", file=sys.stderr)
            return 1
        print(f"App OK: {target} (entry={entry_mod}, {len(files)} client file(s))")
    elif getattr(app_obj, "pages", None) and getattr(app_obj, "runtime", "pyodide") == "pyodide":
        try:
            entry_mod, files, _efn = extract_single_file_client_bundle(app_obj)
        except Exception as exc:  # noqa: BLE001
            print(f"Single-file boundary check FAILED: {exc}", file=sys.stderr)
            return 1
        print(f"App OK: {target} (single-file Pyodide, {len(files)} client file(s))")
    else:
        print(f"App OK: {target} (runtime={getattr(app_obj, 'runtime', 'unknown')})")

    pyodide_dir = resolve_pyodide_dir(getattr(app_obj, "pyodide_dir", None))
    if pyodide_dir is None:
        print(f"Notice: Pyodide {PYODIDE_VERSION} not found locally; run `pyfront runtime fetch`.")
    else:
        print(f"Pyodide runtime OK: {pyodide_dir}")
    return 0


def _resolve_toml_path(explicit: str | None) -> Path | None:
    if explicit:
        return Path(explicit).resolve()
    return find_pyfront_toml(Path.cwd())


def _needs_download(plan: ProvisionReport, *, force: bool) -> list[str]:
    targets: list[str] = []
    for res in plan.resources:
        if not res.required or res.name not in ("pyodide", "three", "client_packages"):
            continue
        if force or res.state in (ResourceState.MISSING, ResourceState.CORRUPT):
            label = (
                f"{res.name} ({res.version})"
                if res.version and res.name != "client_packages"
                else "browser dependencies"
            )
            targets.append(label)
    return targets


def _confirm_downloads_if_interactive(
    plan: ProvisionReport,
    *,
    yes: bool,
    offline: bool,
    force: bool,
    as_json: bool = False,
) -> bool:
    if yes or offline or as_json or not plan.ok:
        return True
    pending = _needs_download(plan, force=force)
    if not pending:
        return True
    if not (sys.stdin.isatty() and sys.stdout.isatty()) or os.environ.get("CI"):
        return True
    print("PyFront needs to download and verify required browser resources:")
    for item in pending:
        print(f"  - {item}")
    try:
        answer = input("Proceed with download? [Y/n]: ").strip().lower()
    except EOFError:
        return False
    return answer in ("", "y", "yes")


def _build_mode(locked: bool, frozen: bool) -> ProvisionMode:
    if locked:
        return ProvisionMode.LOCKED
    if frozen:
        return ProvisionMode.FROZEN
    return ProvisionMode.AUTO


def _cmd_setup(args: argparse.Namespace) -> int:
    if args.locked and args.frozen:
        msg = "Error: --locked and --frozen are mutually exclusive."
        if args.json:
            print(json.dumps({"ok": False, "ready": False, "errors": [msg]}, indent=2))
        else:
            print(msg, file=sys.stderr)
        return 1

    if args.offline and args.force:
        msg = "Error: --offline and --force cannot be used together."
        if args.json:
            print(json.dumps({"ok": False, "ready": False, "errors": [msg]}, indent=2))
        else:
            print(msg, file=sys.stderr)
        return 1

    config_path: Path | None = None
    proj_dir: Path
    if args.config:
        config_path = Path(args.config).resolve()
        if not config_path.is_file():
            msg = f"Error: Configuration file not found: {config_path}"
            if args.json:
                print(json.dumps({"ok": False, "ready": False, "errors": [msg]}, indent=2))
            else:
                print(msg, file=sys.stderr)
            return 1
        proj_dir = Path(args.target).resolve() if args.target else config_path.parent
    elif args.target:
        cand = Path(args.target).resolve()
        if not cand.is_dir():
            msg = f"Error: Project directory not found: {cand}"
            if args.json:
                print(json.dumps({"ok": False, "ready": False, "errors": [msg]}, indent=2))
            else:
                print(msg, file=sys.stderr)
            return 1
        found_in_target = find_pyfront_toml(cand)
        if found_in_target is None:
            msg = (
                f"Error: No pyfront.toml found in {cand} or parent directories. "
                "Create one with `pyfront create` or pass --config PATH."
            )
            if args.json:
                print(json.dumps({"ok": False, "ready": False, "errors": [msg]}, indent=2))
            else:
                print(msg, file=sys.stderr)
            return 1
        config_path = found_in_target
        proj_dir = found_in_target.parent
    else:
        found = find_pyfront_toml(Path.cwd())
        if found is None:
            msg = (
                f"Error: Could not locate pyfront.toml in {Path.cwd()} or parent directories. "
                "Pass a target directory, `--config PATH`, or run `pyfront create <name>`."
            )
            if args.json:
                print(json.dumps({"ok": False, "ready": False, "errors": [msg]}, indent=2))
            else:
                print(msg, file=sys.stderr)
            return 1
        config_path = found
        proj_dir = found.parent

    three_pref: bool | None = True if (args.with_three or args.all) else None
    opts = ProvisionOptions(
        mode=_build_mode(args.locked, args.frozen),
        offline=bool(args.offline),
        force=bool(args.force),
        project_cache=bool(args.project),
        three=three_pref,
        strict_host_deps=False,
    )

    plan = plan_provisioning(proj_dir, config_path=config_path, options=opts)
    if not _confirm_downloads_if_interactive(
        plan,
        yes=bool(args.yes),
        offline=bool(args.offline),
        force=bool(args.force),
        as_json=bool(args.json),
    ):
        print("Setup cancelled before downloading resources.", file=sys.stderr)
        return 1

    report = provision_project(proj_dir, config_path=config_path, options=opts)
    if args.json:
        print(report.to_json())
    else:
        out_stream = sys.stdout if report.ok else sys.stderr
        print(format_cli_provision_output(report, version=__version__), file=out_stream)
    return 0 if report.ok else 1


def _find_app_config_for_dev(
    *,
    app_obj: Any,
    mod: Any,
    cwd_toml: Path | None,
) -> Path | None:
    explicit_toml = getattr(app_obj, "pyfront_toml", None) if app_obj is not None else None
    if explicit_toml is not None:
        return Path(explicit_toml).resolve()
    client_file = getattr(app_obj, "client_file", None) if app_obj is not None else None
    if client_file is not None:
        found = find_pyfront_toml(Path(client_file).resolve().parent)
        if found is not None:
            return found
    mod_file = getattr(mod, "__file__", None) if mod is not None else None
    if mod_file is not None:
        found = find_pyfront_toml(Path(mod_file).resolve().parent)
        if found is not None:
            return found
    return cwd_toml


def _cmd_dev(args: argparse.Namespace) -> int:
    if args.locked and args.frozen:
        print("Error: --locked and --frozen are mutually exclusive.", file=sys.stderr)
        return 1

    mod_name, attr_name = _load_target(args.target)
    if "" not in sys.path:
        sys.path.insert(0, "")

    cwd_toml = find_pyfront_toml(Path.cwd())
    if cwd_toml is not None:
        proj_root_str = str(cwd_toml.parent.resolve())
        if proj_root_str not in sys.path:
            sys.path.insert(0, proj_root_str)
    mod: Any = None
    app_obj: Any = None
    cfg_path: Path | None = cwd_toml

    # When --reload is active and pyfront.toml points to an existing client_entry, avoid
    # importing the app module in the reloader parent process so user code only initializes
    # in the reload worker subprocess.
    can_skip_parent_import = False
    if args.reload and cwd_toml is not None:
        try:
            peek_cfg = load_pyfront_toml(cwd_toml)
            if peek_cfg.app.client_entry:
                cand_entry = (peek_cfg.project_dir / peek_cfg.app.client_entry).resolve()
                if cand_entry.is_file():
                    can_skip_parent_import = True
        except Exception:  # noqa: BLE001
            can_skip_parent_import = False

    if not can_skip_parent_import:
        try:
            mod = importlib.import_module(mod_name)
            app_obj = getattr(mod, attr_name)
        except Exception as exc:  # noqa: BLE001
            print(f"Error loading target {args.target!r}: {exc}", file=sys.stderr)
            return 1
        cfg_path = _find_app_config_for_dev(app_obj=app_obj, mod=mod, cwd_toml=cwd_toml)

    if app_obj is not None and getattr(app_obj, "runtime", "pyodide") == "legacy":
        if args.reload:
            uvicorn.run(f"{mod_name}:{attr_name}", host=args.host, port=args.port, reload=True)
            return 0
        asgi = getattr(app_obj, "asgi_app", app_obj)
        uvicorn.run(asgi, host=args.host, port=args.port, log_level="info")
        return 0

    proj_dir = cfg_path.parent.resolve() if cfg_path is not None else Path.cwd().resolve()
    opts = ProvisionOptions(
        mode=_build_mode(args.locked, args.frozen),
        offline=bool(args.offline),
        force=False,
        project_cache=False,
        three=True if args.with_three else None,
        strict_host_deps=True,
    )

    plan = plan_provisioning(
        proj_dir,
        config_path=cfg_path,
        app_obj=app_obj,
        options=opts,
    )
    if plan.has_host_dependency_issues:
        print(format_host_dependency_failure(plan), file=sys.stderr)
        return 1

    if args.no_auto_setup:
        if not plan.is_ready:
            print(format_cli_provision_output(plan, version=__version__), file=sys.stderr)
            if not plan.remediations:
                print("Run `pyfront setup` to prepare missing resources.", file=sys.stderr)
            return 1
        print(format_cli_provision_output(plan, version=__version__))
    else:
        if not _confirm_downloads_if_interactive(
            plan,
            yes=bool(args.yes),
            offline=bool(args.offline),
            force=False,
            as_json=False,
        ):
            print("Startup cancelled before downloading resources.", file=sys.stderr)
            return 1
        report = provision_project(
            proj_dir,
            config_path=cfg_path,
            app_obj=app_obj,
            options=opts,
        )
        if not report.ok:
            if report.has_host_dependency_issues:
                print(format_host_dependency_failure(report), file=sys.stderr)
            else:
                print(format_cli_provision_output(report, version=__version__), file=sys.stderr)
            return 1
        print(format_cli_provision_output(report, version=__version__))

    print("")
    print(f"Starting PyFront at http://{args.host}:{args.port}")
    if args.reload or app_obj is None:
        uvicorn.run(
            f"{mod_name}:{attr_name}", host=args.host, port=args.port, reload=bool(args.reload)
        )
        return 0
    asgi: Any = getattr(app_obj, "asgi_app", app_obj)
    uvicorn.run(asgi, host=args.host, port=args.port, log_level="info")
    return 0


def _cmd_deps(args: argparse.Namespace) -> int:
    toml_path = _resolve_toml_path(args.config)
    if toml_path is None or not toml_path.is_file():
        print("Error: pyfront.toml not found in current directory or parents.", file=sys.stderr)
        return 1
    try:
        cfg = load_pyfront_toml(toml_path)
        wh = Path(args.wheelhouse).resolve() if args.wheelhouse else None
        pdir = Path(args.pyodide_dir).resolve() if args.pyodide_dir else None
        lock_path = cfg.project_dir / "pyfront.lock.json"

        if args.action == "lock" or not lock_path.is_file():
            lock = resolve_client_dependencies(cfg, pyodide_dir=pdir, wheelhouse_dir=wh)
            write_lockfile(lock, lock_path)
            print(f"Locked {len(lock.packages)} browser package(s) -> {lock_path}")
            if args.action == "lock":
                return 0
        else:
            lock = load_lockfile(lock_path)

        dest = (
            Path(args.dest).resolve()
            if args.dest
            else default_package_cache_dir(cfg.project_dir, pyodide_version=lock.pyodide_version)
        )
        if args.action == "fetch":
            out = fetch_client_packages(
                lock,
                dest_dir=dest,
                from_wheelhouse=wh,
                allow_network=not args.offline,
                force=args.force,
                progress_cb=print,
            )
            print(f"Browser dependencies ready: {out}")
            return 0

        diag = verify_client_packages(lock, dest)
        print(diag.format_summary())
        return 0 if diag.ready else 1
    except Exception as exc:  # noqa: BLE001
        print(f"Dependency command failed: {exc}", file=sys.stderr)
        return 1


def _cmd_doctor(args: argparse.Namespace) -> int:
    ok, checks = run_doctor(
        config_path=Path(args.config) if args.config else None,
        pyodide_dir=args.pyodide_dir,
        target=args.target,
    )
    if args.json:
        print(json.dumps(doctor_as_json(ok, checks), indent=2))
    else:
        print(format_doctor_report(checks))
    return 0 if ok else 1


def _cmd_profile(args: argparse.Namespace) -> int:
    try:
        report = profile_app(
            args.target,
            include_warm=not args.cold_only,
            timeout_seconds=args.timeout,
        )
    except Exception as exc:  # noqa: BLE001
        print(f"Profile failed: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(format_profile_report(report))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pyfront", description="PyFront CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    dev_p = sub.add_parser("dev", help="Run a PyFront app in local development mode")
    dev_p.add_argument("target", help="Import target, e.g. app:app or examples.hello_world.app:app")
    dev_p.add_argument("--host", default="127.0.0.1")
    dev_p.add_argument("--port", type=int, default=8000)
    dev_p.add_argument("--reload", action="store_true", help="Enable Uvicorn auto-reload")
    dev_p.add_argument("--offline", action="store_true", help="Prohibit network access")
    dev_p.add_argument(
        "--no-auto-setup",
        action="store_true",
        help="Validate cached resources without downloading or updating lockfiles",
    )
    dev_p.add_argument(
        "--locked",
        action="store_true",
        help="Require an existing up-to-date pyfront.lock.json",
    )
    dev_p.add_argument(
        "--frozen",
        action="store_true",
        help="Use existing pyfront.lock.json without re-resolution or rewriting",
    )
    dev_p.add_argument(
        "--with-three",
        action="store_true",
        help="Explicitly require Three.js 3D assets",
    )
    dev_p.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help="Skip interactive download confirmation prompts",
    )

    setup_p = sub.add_parser(
        "setup", help="Prepare required Pyodide, Three.js, and client package resources"
    )
    setup_p.add_argument(
        "target",
        nargs="?",
        default=None,
        help="Optional project directory (defaults to current working directory)",
    )
    setup_p.add_argument("--config", default=None, help="Explicit path to pyfront.toml")
    setup_p.add_argument(
        "--with-three", action="store_true", help="Explicitly require Three.js 3D assets"
    )
    setup_p.add_argument(
        "--all",
        action="store_true",
        help="Prepare Pyodide, Three.js, and all declared client dependencies",
    )
    setup_p.add_argument(
        "--project",
        action="store_true",
        help="Store runtime and packages under project-local .pyfront/",
    )
    setup_p.add_argument(
        "--locked", action="store_true", help="Require a matching existing pyfront.lock.json"
    )
    setup_p.add_argument(
        "--frozen",
        action="store_true",
        help="Consume existing pyfront.lock.json without re-resolution or rewriting",
    )
    setup_p.add_argument("--offline", action="store_true", help="Prohibit network downloads")
    setup_p.add_argument(
        "--force", action="store_true", help="Force re-download and full SHA-256 verification"
    )
    setup_p.add_argument(
        "-y", "--yes", action="store_true", help="Skip interactive download confirmation"
    )
    setup_p.add_argument("--json", action="store_true", help="Emit structured JSON report")

    create_p = sub.add_parser("create", help="Scaffold a new Python-native PyFront application")
    create_p.add_argument("name", help="Project directory name")
    create_p.add_argument(
        "--template",
        default="minimal",
        choices=list(TEMPLATE_NAMES),
        help="Starter template: minimal, multipage, dashboard, ai, or advanced",
    )
    create_p.add_argument("--force", action="store_true", help="Allow writing into existing dir")

    chk_p = sub.add_parser("check", help="Validate app imports and client execution boundaries")
    chk_p.add_argument("target", help="Import target (app:app) or client Python file path")

    deps_p = sub.add_parser("deps", help="Resolve, fetch, and verify browser Python dependencies")
    deps_p.add_argument("action", choices=["lock", "fetch", "check"])
    deps_p.add_argument("--config", default=None, help="Path to pyfront.toml")
    deps_p.add_argument("--pyodide-dir", default=None, help="Explicit Pyodide directory")
    deps_p.add_argument("--wheelhouse", default=None, help="Local offline wheelhouse directory")
    deps_p.add_argument("--dest", default=None, help="Target cache directory")
    deps_p.add_argument("--offline", action="store_true", help="Disallow network downloads")
    deps_p.add_argument("--force", action="store_true", help="Re-copy or re-download wheels")

    doc_p = sub.add_parser("doctor", help="Diagnose PyFront runtime and dependency health")
    doc_p.add_argument("--config", default=None, help="Optional pyfront.toml path")
    doc_p.add_argument("--pyodide-dir", default=None, help="Explicit Pyodide directory")
    doc_p.add_argument("--target", default=None, help="Optional import target (`app:app`) to check")
    doc_p.add_argument("--json", action="store_true", help="Emit structured JSON diagnostics")

    prof_p = sub.add_parser("profile", help="Profile cold/warm startup and runtime timings")
    prof_p.add_argument("target", help="Import target (`app:app`)")
    prof_p.add_argument("--cold-only", action="store_true", help="Skip warm reload pass")
    prof_p.add_argument("--timeout", type=float, default=30.0, help="Boot timeout in seconds")
    prof_p.add_argument("--json", action="store_true", help="Emit JSON metrics")

    sub.add_parser("info", help="Print local PyFront environment details")
    rt_p = sub.add_parser(
        "runtime", help="Manage self-hosted Pyodide and Three.js WebAssembly/ESM assets"
    )
    rt_p.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=["status", "fetch", "verify"],
        help="Runtime action: status (default), fetch, or verify",
    )
    rt_p.add_argument("--pyodide-dir", default=None, help="Explicit Pyodide directory")
    rt_p.add_argument("--three-dir", default=None, help="Explicit Three.js directory")
    rt_p.add_argument("--three", action="store_true", help="Operate on optional Three.js 3D assets")
    rt_p.add_argument("--dest", default=None, help="Destination directory for fetch")
    rt_p.add_argument("--project", action="store_true", help="Fetch into ./.pyfront/runtime/...")
    rt_p.add_argument("--from-archive", default=None, help="Offline local .tgz archive")
    rt_p.add_argument("--force", action="store_true", help="Re-download and re-extract assets")

    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.command == "info":
        print(f"PyFront {__version__}")
        print(f"Python  {platform.python_version()} ({sys.executable})")
        print(f"OS      {platform.platform()}")
        return 0

    if args.command == "runtime":
        if args.three:
            if args.action == "fetch":
                if args.dest:
                    dest = Path(args.dest)
                elif args.project:
                    dest = Path.cwd() / ".pyfront" / "runtime" / "three" / THREE_VERSION
                else:
                    dest = default_three_cache_dir()
                try:
                    out_dir = fetch_three_runtime(
                        dest=dest,
                        from_archive=Path(args.from_archive) if args.from_archive else None,
                        force=args.force,
                        progress_cb=print,
                    )
                    print(f"Three.js runtime ready: {out_dir}")
                    return 0
                except Exception as exc:  # noqa: BLE001
                    print(f"Error fetching Three.js {THREE_VERSION}: {exc}", file=sys.stderr)
                    return 1

            resolved_three = resolve_three_dir(args.three_dir)
            print(f"Target Three.js version: {THREE_VERSION}")
            if resolved_three is None:
                print("Status: NOT FOUND")
                print("Run `pyfront runtime fetch --three` to cache verified Three.js assets.")
                return 1
            if args.action == "verify":
                ok, errs = verify_three_runtime(resolved_three)
                if ok:
                    print(f"Verified Three.js SHA-256 hashes OK ({resolved_three})")
                    return 0
                print(f"Verification FAILED ({resolved_three}):", file=sys.stderr)
                for err in errs:
                    print(f"  - {err}", file=sys.stderr)
                return 1
            print(f"Status: READY ({resolved_three})")
            return 0

        if args.action == "fetch":
            if args.dest:
                dest = Path(args.dest)
            elif args.project:
                dest = Path.cwd() / ".pyfront" / "runtime" / "pyodide" / PYODIDE_VERSION
            else:
                dest = default_user_cache_dir()
            try:
                out_dir = fetch_pyodide_runtime(
                    dest=dest,
                    from_archive=Path(args.from_archive) if args.from_archive else None,
                    force=args.force,
                    progress_cb=print,
                )
                print(f"Runtime ready: {out_dir}")
                return 0
            except Exception as exc:  # noqa: BLE001
                print(f"Error fetching Pyodide {PYODIDE_VERSION}: {exc}", file=sys.stderr)
                return 1

        resolved = resolve_pyodide_dir(args.pyodide_dir)
        print(f"Target Pyodide version: {PYODIDE_VERSION}")
        if resolved is None:
            print("Status: NOT FOUND")
            print("Run `pyfront runtime fetch` to download and verify self-hosted Pyodide assets.")
            return 1

        if args.action == "verify":
            ok, errs = verify_pyodide_runtime(resolved)
            if ok:
                print(f"Verified SHA-256 hashes OK ({resolved})")
                return 0
            print(f"Verification FAILED ({resolved}):", file=sys.stderr)
            for err in errs:
                print(f"  - {err}", file=sys.stderr)
            return 1

        print(f"Status: READY ({resolved})")
        return 0

    if args.command == "create":
        return _cmd_create(args.name, force=args.force, template=args.template)

    if args.command == "check":
        return _cmd_check(args.target)

    if args.command == "deps":
        return _cmd_deps(args)

    if args.command == "doctor":
        return _cmd_doctor(args)

    if args.command == "profile":
        return _cmd_profile(args)

    if args.command == "setup":
        return _cmd_setup(args)

    if args.command == "dev":
        return _cmd_dev(args)

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
