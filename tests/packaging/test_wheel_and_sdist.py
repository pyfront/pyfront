"""Packaging, archive integrity, and isolated outside-repo install tests."""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tarfile
import time
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import httpx
import pytest
from playwright.sync_api import sync_playwright

import pyfront
from pyfront.browser_runtime.assets import resolve_pyodide_dir, resolve_three_dir

pytestmark = pytest.mark.browser

REPO_ROOT = Path(__file__).resolve().parents[2]


def _venv_python(venv_dir: Path) -> Path:
    if sys.platform == "win32":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


def _venv_exe(venv_dir: Path, name: str) -> Path:
    suffix = ".exe" if sys.platform == "win32" else ""
    folder = "Scripts" if sys.platform == "win32" else "bin"
    return venv_dir / folder / f"{name}{suffix}"


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _run(
    cmd: list[str],
    *,
    cwd: Path,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    merged = os.environ.copy()
    merged.pop("PYTHONPATH", None)
    if env:
        merged.update(env)
    proc = subprocess.run(
        cmd,
        cwd=cwd,
        env=merged,
        text=True,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        raise AssertionError(
            f"Command {cmd!r} failed ({proc.returncode}):\n"
            f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    return proc


def _dist_build_and_install_modes() -> tuple[list[str], list[str], dict[str, str]]:
    """Return (build_flags, install_flags, extra_env) for offline, wheelhouse, or online CI."""
    wh = os.environ.get("PYFRONT_PACKAGING_WHEELHOUSE", "").strip()
    if wh:
        wh_path = str(Path(wh).resolve())
        return (
            ["--offline", "--no-cache"],
            ["--offline", "--no-cache", "--no-index", "--find-links", wh_path],
            {"UV_FIND_LINKS": wh_path, "UV_NO_INDEX": "1", "UV_NO_CACHE": "1"},
        )
    if os.environ.get("PYFRONT_PACKAGING_ALLOW_ONLINE") == "1":
        return ([], [], {})
    return (["--offline"], ["--offline"], {})


def _runtime_env(work_dir: Path) -> dict[str, str]:
    env: dict[str, str] = {"PYTHONUTF8": "1"}
    pyodide_dir = resolve_pyodide_dir(REPO_ROOT)
    three_dir = resolve_three_dir(REPO_ROOT)
    if pyodide_dir is not None:
        env["PYFRONT_PYODIDE_DIR"] = str(pyodide_dir)
    if three_dir is not None:
        env["PYFRONT_THREE_DIR"] = str(three_dir)
    # Keep working directory strictly outside D:\PYFRONT
    env["HOME"] = str(work_dir)
    return env


@contextmanager
def _serve_isolated_app(
    venv_py: Path,
    app_dir: Path,
    env: dict[str, str],
) -> Iterator[str]:
    port = _find_free_port()
    proc = subprocess.Popen(
        [
            str(venv_py),
            "-m",
            "uvicorn",
            "app:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        cwd=app_dir,
        env={**os.environ, **env},
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    base_url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 20.0
    try:
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                out, err = proc.communicate(timeout=2)
                pytest.fail(f"Isolated server exited early ({proc.returncode}): {out}\n{err}")
            try:
                resp = httpx.get(f"{base_url}/_pyfront/health", timeout=0.5)
                if resp.status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.1)
        else:
            pytest.fail("Isolated server did not become healthy within timeout.")
        yield base_url
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


def test_wheel_and_sdist_contents_and_clean_isolated_installs(tmp_path: Path) -> None:
    dist_dir = tmp_path / "dist"
    build_flags, install_flags, uv_extra_env = _dist_build_and_install_modes()
    _run(
        [
            "uv",
            "build",
            "--wheel",
            "--sdist",
            "--out-dir",
            str(dist_dir),
            *build_flags,
        ],
        cwd=REPO_ROOT,
        env=uv_extra_env,
    )

    expected_version = pyfront.__version__
    assert expected_version == "0.1.0a2"

    wheels = list(dist_dir.glob("*.whl"))
    sdists = list(dist_dir.glob("*.tar.gz"))
    assert len(wheels) == 1
    assert len(sdists) == 1
    wheel_path, sdist_path = wheels[0], sdists[0]
    assert wheel_path.name == f"pyfront_web-{expected_version}-py3-none-any.whl"
    assert sdist_path.name == f"pyfront_web-{expected_version}.tar.gz"

    # 1. Verify wheel contains runtime assets, bridge JS, 3D package, py.typed, and no dev leakage.
    with zipfile.ZipFile(wheel_path) as zf:
        names = zf.namelist()
        dist_info = f"pyfront_web-{expected_version}.dist-info"
        assert "pyfront/py.typed" in names
        assert f"{dist_info}/licenses/LICENSE" in names
        assert f"{dist_info}/licenses/THIRD_PARTY_NOTICES.md" in names
        whl_meta = zf.read(f"{dist_info}/METADATA").decode("utf-8")
        assert "Name: pyfront-web" in whl_meta
        assert f"Version: {expected_version}" in whl_meta
        assert "License-Expression: Apache-2.0" in whl_meta
        assert "Project-URL: Repository, https://github.com/pyfront/pyfront" in whl_meta
        assert "PyFront" in whl_meta
        assert "pyfront/assets/.vite/manifest.json" in names
        assert any(
            n.startswith("pyfront/assets/") and n.endswith(".js") for n in names
        ), "Built frontend ESM chunk missing from wheel"
        for js_name in (
            "anim.js",
            "canvas.js",
            "graphics3d.js",
            "main.js",
            "styles.css",
            "svg.js",
            "sw.js",
            "worker.js",
        ):
            assert f"pyfront/browser_runtime/bridge/{js_name}" in names
        for mod_name in ("__init__.py", "core.py", "geometry.py", "materials.py", "math3d.py"):
            assert f"pyfront/browser_runtime/client/graphics3d/{mod_name}" in names
        assert "pyfront/graphics3d/__init__.py" in names
        for prov_mod in (
            "__init__.py",
            "models.py",
            "locks.py",
            "detect.py",
            "host.py",
            "engine.py",
            "ui.py",
        ):
            assert f"pyfront/provisioning/{prov_mod}" in names
        forbidden_wheel = (
            ".venv",
            ".pyfront",
            "node_modules",
            "experiments",
            ".env",
            ".pem",
            ".key",
            "pyfront_brand_assets",
            "docs/assets",
            "pyfront-horizontal",
            "pyfront-symbol",
            "pyfront-repo-banner",
        )
        for forbidden in forbidden_wheel:
            assert not any(forbidden in n for n in names), f"Unexpected {forbidden} in wheel"

    # 2. Verify sdist includes packaging metadata + open-source docs and excludes local artifacts.
    with tarfile.open(sdist_path, "r:gz") as tf:
        tnames = tf.getnames()
        for required_doc in (
            "pyproject.toml",
            "LICENSE",
            "README.md",
            "CHANGELOG.md",
            "SECURITY.md",
            "CONTRIBUTING.md",
            "CODE_OF_CONDUCT.md",
            "THIRD_PARTY_NOTICES.md",
        ):
            assert any(n.endswith(f"/{required_doc}") for n in tnames), f"Missing {required_doc}"
        for forbidden in (
            "/.venv",
            "/.pyfront",
            "/node_modules",
            "/experiments",
            "/pyfront_brand_assets",
            "/.env",
            "/dist/",
        ):
            assert not any(forbidden in n for n in tnames), f"Unexpected {forbidden} in sdist"

    # 3. Clean isolated wheel install outside D:\PYFRONT.
    wheel_venv = tmp_path / "wheel_venv"
    wheel_work = tmp_path / "wheel_work"
    wheel_work.mkdir()
    _run(["uv", "venv", str(wheel_venv), "--python", sys.executable], cwd=wheel_work)
    wheel_py = _venv_python(wheel_venv)
    _run(
        [
            "uv",
            "pip",
            "install",
            "--python",
            str(wheel_py),
            *install_flags,
            "--no-build-isolation",
            str(wheel_path),
        ],
        cwd=wheel_work,
        env=uv_extra_env,
    )

    env = _runtime_env(wheel_work)
    loc = _run(
        [
            str(wheel_py),
            "-c",
            (
                "import importlib.metadata as im, pathlib, pyfront, "
                "pyfront.graphics, pyfront.svg, pyfront.graphics3d; "
                f"assert im.version('pyfront-web') == {expected_version!r}; "
                "print(pathlib.Path(pyfront.__file__).resolve())"
            ),
        ],
        cwd=wheel_work,
        env=env,
    ).stdout.strip()
    assert Path(loc).is_relative_to(wheel_venv.resolve()), (
        f"Expected pyfront inside {wheel_venv}, got {loc}"
    )

    pyfront_cli = str(_venv_exe(wheel_venv, "pyfront"))
    assert "setup" in _run([pyfront_cli, "--help"], cwd=wheel_work, env=env).stdout
    assert "--with-three" in _run([pyfront_cli, "setup", "--help"], cwd=wheel_work, env=env).stdout
    assert "--no-auto-setup" in _run([pyfront_cli, "dev", "--help"], cwd=wheel_work, env=env).stdout
    info_out = _run([pyfront_cli, "info"], cwd=wheel_work, env=env).stdout
    assert expected_version in info_out

    if resolve_pyodide_dir(REPO_ROOT) and resolve_three_dir(REPO_ROOT):
        _run([pyfront_cli, "runtime", "verify", "--three"], cwd=wheel_work, env=env)
        doc_out = _run([pyfront_cli, "doctor", "--json"], cwd=wheel_work, env=env).stdout
        assert json.loads(doc_out)["ok"] is True

    # Test onboarding flow strictly from isolated wheel installation.
    _run([pyfront_cli, "create", "demo-app", "--template", "minimal"], cwd=wheel_work, env=env)
    demo_dir = wheel_work / "demo-app"
    assert (
        f'"pyfront-web>={expected_version}"'
        in (demo_dir / "pyproject.toml").read_text(encoding="utf-8")
    )
    _run([pyfront_cli, "check", "app:app"], cwd=demo_dir, env=env)
    with _serve_isolated_app(wheel_py, demo_dir, env) as base_url:
        r_html = httpx.get(base_url, timeout=5.0)
        assert r_html.status_code == 200
        assert "/_pyfront/bridge/main.js" in r_html.text
        for bridge_asset in ("main.js", "worker.js", "sw.js", "styles.css"):
            response = httpx.get(
                f"{base_url}/_pyfront/bridge/{bridge_asset}", timeout=5.0
            )
            assert response.status_code == 200
            assert response.content
        service_worker = httpx.get(f"{base_url}/sw.js", timeout=5.0)
        assert service_worker.status_code == 200
        assert service_worker.headers["service-worker-allowed"] == "/"
        assert "__PYODIDE_VERSION__" not in service_worker.text
        assert "__THREE_VERSION__" not in service_worker.text

    # 4. Clean isolated sdist install outside D:\PYFRONT.
    sdist_venv = tmp_path / "sdist_venv"
    sdist_work = tmp_path / "sdist_work"
    sdist_work.mkdir()
    _run(["uv", "venv", str(sdist_venv), "--python", sys.executable], cwd=sdist_work)
    sdist_py = _venv_python(sdist_venv)
    _run(
        [
            "uv",
            "pip",
            "install",
            "--python",
            str(sdist_py),
            *install_flags,
            str(sdist_path),
        ],
        cwd=sdist_work,
        env=uv_extra_env,
    )
    sdist_loc = _run(
        [
            str(sdist_py),
            "-c",
            (
                "import importlib.metadata as im, pathlib, pyfront; "
                f"assert im.version('pyfront-web') == {expected_version!r}; "
                "print(pathlib.Path(pyfront.__file__).resolve())"
            ),
        ],
        cwd=sdist_work,
        env=_runtime_env(sdist_work),
    ).stdout.strip()
    assert Path(sdist_loc).is_relative_to(sdist_venv.resolve())
    sdist_cli = str(_venv_exe(sdist_venv, "pyfront"))
    sdist_env = _runtime_env(sdist_work)
    _run([sdist_cli, "create", "sdist-app", "--template", "minimal"], cwd=sdist_work, env=sdist_env)
    _run([sdist_cli, "check", "app:app"], cwd=sdist_work / "sdist-app", env=sdist_env)

    # 5. Browser runtime verification from copied examples served by isolated wheel venv.
    if resolve_pyodide_dir(REPO_ROOT) is None or resolve_three_dir(REPO_ROOT) is None:
        pytest.skip("Self-hosted Pyodide/Three runtime assets absent; skipped browser check.")

    isolated_examples = wheel_work / "isolated_examples"
    sample_apps = (
        "hello-world-py",
        "canvas-drawing",
        "vector-editor",
        "3d-interactive-playground",
    )
    for ex_name in sample_apps:
        shutil.copytree(REPO_ROOT / "examples" / ex_name, isolated_examples / ex_name)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            for ex_name, expected_selector in (
                ("hello-world-py", "h1"),
                ("canvas-drawing", "canvas"),
                ("vector-editor", "svg"),
                ("3d-interactive-playground", "canvas"),
            ):
                ex_dir = isolated_examples / ex_name
                with _serve_isolated_app(wheel_py, ex_dir, env) as ex_url:
                    page = browser.new_page()
                    console_errors: list[str] = []
                    page_errors: list[str] = []
                    page.on(
                        "console",
                        lambda msg, errs=console_errors: errs.append(msg.text)
                        if msg.type == "error"
                        else None,
                    )
                    page.on(
                        "pageerror",
                        lambda err, errs=page_errors: errs.append(str(err)),
                    )
                    page.goto(ex_url, wait_until="domcontentloaded")
                    page.wait_for_function(
                        "() => window.__PYFRONT_RUNTIME__?.lifecycle === 'ready'",
                        timeout=60000,
                    )
                    page.wait_for_selector(expected_selector, timeout=15000)
                    assert not console_errors, f"{ex_name} console errors: {console_errors}"
                    assert not page_errors, f"{ex_name} page errors: {page_errors}"
                    page.close()
        finally:
            browser.close()
