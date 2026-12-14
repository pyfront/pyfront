"""Tests for Phase G1 (runtime optimization/snapshots) and Phase G2 (pyfront.toml & deps)."""

from __future__ import annotations

import hashlib
import socket
import threading
import time
import zipfile
from pathlib import Path

import httpx
import pytest
import uvicorn
from playwright.sync_api import sync_playwright

import pyfront as pf
from pyfront.browser_runtime.boundary import ExecutionBoundaryError, collect_client_bundle
from pyfront.cli.main import main as cli_main
from pyfront.deps import (
    DependencyConfigError,
    IncompatiblePackageError,
    build_pyodide_lock_payload,
    load_lockfile,
    load_pyfront_toml,
    locked_import_names,
    resolve_client_dependencies,
    write_lockfile,
)


def _make_wheel(
    dest_dir: Path,
    *,
    name: str,
    version: str,
    tag: str = "py3-none-any",
    code: str | None = None,
    requires_dist: list[str] | None = None,
) -> Path:
    dest_dir.mkdir(parents=True, exist_ok=True)
    dist_name = name.replace("-", "_")
    fname = f"{dist_name}-{version}-{tag}.whl"
    whl_path = dest_dir / fname
    dist_info = f"{dist_name}-{version}.dist-info"

    meta_lines = [
        "Metadata-Version: 2.1",
        f"Name: {name}",
        f"Version: {version}",
    ]
    for req in requires_dist or ():
        meta_lines.append(f"Requires-Dist: {req}")

    with zipfile.ZipFile(whl_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"{dist_info}/METADATA", "\n".join(meta_lines) + "\n")
        zf.writestr(f"{dist_info}/WHEEL", f"Wheel-Version: 1.0\nTag: {tag}\n")
        zf.writestr(f"{dist_info}/top_level.txt", f"{dist_name}\n")
        zf.writestr(
            f"{dist_name}/__init__.py",
            code
            or f"def banner(label: str) -> str:\n    return f'[{name} {version}] {{label}}'\n",
        )
        zf.writestr(f"{dist_info}/RECORD", "")
    return whl_path


def test_pyfront_toml_parsing_and_server_dependency_isolation(tmp_path: Path) -> None:
    good_toml = tmp_path / "pyfront.toml"
    good_toml.write_text(
        """
[app]
name = "analytics"

[runtime]
python = "3.14"
engine = "pyodide"
version = "314.0.8"

[client]
dependencies = ["numpy", "pydantic>=2.0"]

[server]
dependencies = ["sqlalchemy>=2.0"]
""",
        encoding="utf-8",
    )
    cfg = load_pyfront_toml(good_toml)
    assert cfg.app.name == "analytics"
    assert cfg.runtime.version == "314.0.8"
    assert cfg.client.dependencies == ("numpy", "pydantic>=2.0")
    assert cfg.server.dependencies == ("sqlalchemy>=2.0",)

    bad_toml = tmp_path / "bad.toml"
    bad_toml.write_text(
        """
[client]
dependencies = ["sqlalchemy>=2.0"]
""",
        encoding="utf-8",
    )
    with pytest.raises(DependencyConfigError, match="Server-only dependency"):
        load_pyfront_toml(bad_toml)

    bad_engine = tmp_path / "bad_engine.toml"
    bad_engine.write_text(
        """
[runtime]
engine = "react"
""",
        encoding="utf-8",
    )
    with pytest.raises(DependencyConfigError, match="Unsupported browser runtime engine"):
        load_pyfront_toml(bad_engine)


@pytest.mark.runtime_assets
def test_pyodide_lock_resolution_and_native_wheel_rejection(tmp_path: Path) -> None:
    toml_path = tmp_path / "pyfront.toml"
    toml_path.write_text(
        """
[app]
name = "sci-ui"

[runtime]
python = "3.14"
engine = "pyodide"
version = "314.0.8"

[client]
dependencies = ["pydantic>=2.0,<3.0"]
""",
        encoding="utf-8",
    )
    cfg = load_pyfront_toml(toml_path)
    lock = resolve_client_dependencies(cfg)
    assert "pydantic" in lock.packages
    # Transitive dependencies from Pyodide lockfile resolved automatically
    assert "pydantic-core" in lock.packages or "pydantic_core" in lock.packages
    assert "typing-extensions" in lock.packages
    assert "pydantic" in locked_import_names(lock)

    lock_file = tmp_path / "pyfront.lock.json"
    write_lockfile(lock, lock_file)
    reloaded = load_lockfile(lock_file)
    assert reloaded.digest() == lock.digest()
    minimal_payload = build_pyodide_lock_payload(reloaded)
    assert set(minimal_payload["packages"].keys()) == set(lock.packages.keys())

    # Conflicting version constraint against pinned Pyodide fails loudly
    conflict_toml = tmp_path / "conflict.toml"
    conflict_toml.write_text('[client]\ndependencies = ["numpy==0.0.1"]\n', encoding="utf-8")
    with pytest.raises(IncompatiblePackageError, match="does not satisfy"):
        resolve_client_dependencies(load_pyfront_toml(conflict_toml))

    # Incompatible native Windows wheel inside local wheelhouse fails loudly
    bad_wh = tmp_path / "bad_wh"
    _make_wheel(bad_wh, name="nativefast", version="1.0.0", tag="cp314-cp314-win_amd64")
    native_toml = tmp_path / "native.toml"
    native_toml.write_text('[client]\ndependencies = ["nativefast"]\n', encoding="utf-8")
    with pytest.raises(IncompatiblePackageError, match="targets platform 'win_amd64'"):
        resolve_client_dependencies(load_pyfront_toml(native_toml), wheelhouse_dir=bad_wh)


@pytest.mark.runtime_assets
def test_offline_wheel_cli_fetch_verify_and_boundary_enforcement(tmp_path: Path) -> None:
    wh = tmp_path / "wheelhouse"
    _make_wheel(wh, name="tinyfmt", version="1.2.0")

    (tmp_path / "pyfront.toml").write_text(
        """
[app]
name = "offline-app"

[runtime]
python = "3.14"
engine = "pyodide"
version = "314.0.8"

[client]
dependencies = ["tinyfmt>=1.0"]
""",
        encoding="utf-8",
    )

    assert (
        cli_main(
            [
                "deps",
                "lock",
                "--config",
                str(tmp_path / "pyfront.toml"),
                "--wheelhouse",
                str(wh),
            ]
        )
        == 0
    )
    assert (tmp_path / "pyfront.lock.json").is_file()

    assert (
        cli_main(
            [
                "deps",
                "fetch",
                "--config",
                str(tmp_path / "pyfront.toml"),
                "--wheelhouse",
                str(wh),
                "--offline",
            ]
        )
        == 0
    )
    assert cli_main(["deps", "check", "--config", str(tmp_path / "pyfront.toml")]) == 0
    assert cli_main(["doctor", "--config", str(tmp_path / "pyfront.toml")]) == 0

    # Tampered cached wheel is caught immediately by SHA-256 check
    cached_whl = (
        tmp_path / ".pyfront" / "packages" / "314.0.8" / "tinyfmt-1.2.0-py3-none-any.whl"
    )
    assert cached_whl.is_file()
    original_bytes = cached_whl.read_bytes()
    cached_whl.write_bytes(b"corrupted-zip-data")
    assert cli_main(["deps", "check", "--config", str(tmp_path / "pyfront.toml")]) == 1
    cached_whl.write_bytes(original_bytes)

    # Client AST boundary allows declared `tinyfmt`, blocks undeclared third-party or server modules
    lock = load_lockfile(tmp_path / "pyfront.lock.json")
    client_ok = tmp_path / "client_ok.py"
    client_ok.write_text(
        "import tinyfmt\nimport pyfront as pf\ndef home(): return pf.Text(tinyfmt.banner('ok'))\n",
        encoding="utf-8",
    )
    _, bundle = collect_client_bundle(client_ok, allowed_packages=locked_import_names(lock))
    assert "user_client.py" in bundle

    client_undeclared = tmp_path / "client_undeclared.py"
    client_undeclared.write_text("import undeclared_pkg\n", encoding="utf-8")
    with pytest.raises(ExecutionBoundaryError, match="Undeclared third-party package"):
        collect_client_bundle(client_undeclared, allowed_packages=locked_import_names(lock))


@pytest.mark.browser
def test_browser_pyodide_loads_cached_wheel_and_uses_warm_snapshot_cache(tmp_path: Path) -> None:
    wh = tmp_path / "wheelhouse"
    _make_wheel(
        wh,
        name="tinybadge",
        version="2.0.1",
        code="def format_badge(tag: str) -> str:\n    return f'tinybadge:{tag}'\n",
    )

    (tmp_path / "pyfront.toml").write_text(
        """
[app]
name = "deps-e2e"

[runtime]
python = "3.14"
engine = "pyodide"
version = "314.0.8"
snapshot_cache = true

[client]
dependencies = ["tinybadge==2.0.1"]
""",
        encoding="utf-8",
    )
    assert (
        cli_main(
            [
                "deps",
                "lock",
                "--config",
                str(tmp_path / "pyfront.toml"),
                "--wheelhouse",
                str(wh),
            ]
        )
        == 0
    )
    assert (
        cli_main(
            [
                "deps",
                "fetch",
                "--config",
                str(tmp_path / "pyfront.toml"),
                "--wheelhouse",
                str(wh),
                "--offline",
            ]
        )
        == 0
    )

    client_py = tmp_path / "client.py"
    client_py.write_text(
        """
import tinybadge
import pyfront as pf

def home():
    diag = pf.runtime_diagnostics()
    return pf.Page(
        pf.Column(
            pf.Text(tinybadge.format_badge("G2-OK"), test_id="pkg-output"),
            pf.Text(lambda: f"snap={diag['snapshot_hit']}", test_id="snap-flag"),
        )
    )
""",
        encoding="utf-8",
    )

    app = pf.App(
        title="Deps & Snapshot Test",
        client_file=client_py,
        pyfront_toml=tmp_path / "pyfront.toml",
    )

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        port = int(s.getsockname()[1])

    server = uvicorn.Server(
        uvicorn.Config(app.asgi_app, host="127.0.0.1", port=port, log_level="error")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        try:
            if httpx.get(f"{base_url}/_pyfront/health", timeout=0.5).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.05)

    try:
        # Verify cached wheel endpoint serves exact immutable wheel bytes
        whl_resp = httpx.get(
            f"{base_url}/_pyfront/packages/314.0.8/tinybadge-2.0.1-py3-none-any.whl"
        )
        assert whl_resp.status_code == 200
        expected_sha = hashlib.sha256(
            (wh / "tinybadge-2.0.1-py3-none-any.whl").read_bytes()
        ).hexdigest()
        assert hashlib.sha256(whl_resp.content).hexdigest() == expected_sha

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            ctx = browser.new_context()
            console_errors: list[str] = []
            page_errors: list[str] = []

            page1 = ctx.new_page()
            page1.on(
                "console",
                lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
            )
            page1.on("pageerror", lambda err: page_errors.append(str(err)))
            page1.goto(f"{base_url}/", wait_until="domcontentloaded")
            try:
                page1.wait_for_function(
                    "() => window.__PYFRONT_RUNTIME__?.lifecycle === 'ready'",
                    timeout=10000,
                )
            except Exception:
                print("LIFECYCLE:", page1.evaluate("() => window.__PYFRONT_RUNTIME__?.lifecycle"))
                print("ERR_CARD:", page1.locator("#pf-runtime-error").all_text_contents())
                print("CONSOLE:", console_errors)
                raise
            assert page1.get_by_test_id("pkg-output").text_content() == "tinybadge:G2-OK"
            assert page1.get_by_test_id("snap-flag").text_content() == "snap=False"
            # Allow background IDB write to settle before opening warm reload
            page1.wait_for_timeout(450)
            page1.close()

            # Second visit restores from IndexedDB snapshot with package already unpacked!
            page2 = ctx.new_page()
            page2.on(
                "console",
                lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
            )
            page2.on("pageerror", lambda err: page_errors.append(str(err)))
            page2.goto(f"{base_url}/", wait_until="domcontentloaded")
            page2.wait_for_function(
                "() => window.__PYFRONT_RUNTIME__?.lifecycle === 'ready'",
                timeout=30000,
            )
            assert page2.get_by_test_id("pkg-output").text_content() == "tinybadge:G2-OK"
            assert page2.get_by_test_id("snap-flag").text_content() == "snap=True"
            snap_hit = page2.evaluate("() => window.__PYFRONT_RUNTIME__.timings.snapshotHit")
            assert snap_hit is True
            assert console_errors == []
            assert page_errors == []
            browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=5)
