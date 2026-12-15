"""K1.3 live online integration test against real endpoints using isolated wheel install.

Requires explicit opt-in via `PYFRONT_RUN_ONLINE_PACKAGE_TEST=1`.
Skipped cleanly during normal offline development and offline CI jobs.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


def _venv_python(venv_dir: Path) -> Path:
    return venv_dir / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")


def _venv_exe(venv_dir: Path, name: str) -> Path:
    suffix = ".exe" if sys.platform == "win32" else ""
    folder = "Scripts" if sys.platform == "win32" else "bin"
    return venv_dir / folder / f"{name}{suffix}"


def _run(cmd: list[str], *, cwd: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(cmd, cwd=cwd, env=env, text=True, capture_output=True, check=False)
    if proc.returncode != 0:
        raise AssertionError(
            f"Command {cmd!r} failed ({proc.returncode}):\n"
            f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    return proc


@pytest.mark.online
@pytest.mark.skipif(
    os.environ.get("PYFRONT_RUN_ONLINE_PACKAGE_TEST") != "1",
    reason="Online provisioning test requires explicit PYFRONT_RUN_ONLINE_PACKAGE_TEST=1 opt-in.",
)
def test_live_online_isolated_wheel_provisioning_workflow(tmp_path: Path) -> None:
    dist_dir = tmp_path / "dist"
    _run(
        ["uv", "build", "--wheel", "--out-dir", str(dist_dir)], cwd=REPO_ROOT, env=os.environ.copy()
    )
    wheels = list(dist_dir.glob("pyfront_web-*.whl"))
    assert len(wheels) == 1
    wheel_path = wheels[0]

    # Install built candidate wheel into a fresh isolated environment outside repo
    venv_dir = tmp_path / "fresh_venv"
    work_dir = tmp_path / "isolated_work"
    work_dir.mkdir()
    _run(
        ["uv", "venv", str(venv_dir), "--python", sys.executable],
        cwd=work_dir,
        env=os.environ.copy(),
    )
    vpy = _venv_python(venv_dir)
    _run(
        ["uv", "pip", "install", "--python", str(vpy), "--no-build-isolation", str(wheel_path)],
        cwd=work_dir,
        env=os.environ.copy(),
    )

    isolated_cache = (tmp_path / "online_cache").resolve()
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env["LOCALAPPDATA"] = str(isolated_cache)
    env["XDG_CACHE_HOME"] = str(isolated_cache)
    env.pop("PYFRONT_PYODIDE_DIR", None)
    env.pop("PYFRONT_THREE_DIR", None)

    # Verify import namespace, distribution metadata, core deps, and absence of dev tools
    meta_proc = _run(
        [
            str(vpy),
            "-c",
            (
                "import importlib.metadata as im, importlib.util, json, pyfront, "
                "pyfront.provisioning, starlette, uvicorn; "
                "assert pyfront.__version__ == '0.1.0a0'; "
                "assert im.version('pyfront-web') == pyfront.__version__; "
                "assert importlib.util.find_spec('pytest') is None; "
                "print(json.dumps({'distribution': 'pyfront-web', "
                "'version': im.version('pyfront-web'), "
                "'module_path': pyfront.__file__}))"
            ),
        ],
        cwd=work_dir,
        env=env,
    )
    print(f"\n[K1.3.1] wheel={wheel_path.name} size_bytes={wheel_path.stat().st_size}")
    print(f"[K1.3.1] isolated_install={meta_proc.stdout.strip()}")

    cli = str(_venv_exe(venv_dir, "pyfront"))

    # Create isolated 2D project with a real browser package dependency
    proj_2d = work_dir / "app_2d"
    proj_2d.mkdir()
    (proj_2d / "client").mkdir()
    (proj_2d / "client" / "main.py").write_text(
        "from packaging.version import Version\nimport pyfront as pf\n"
        "def home(): return pf.Text(str(Version('1.0')))\n",
        encoding="utf-8",
    )
    (proj_2d / "app.py").write_text(
        "import pyfront as pf\nfrom pathlib import Path\n"
        "app = pf.App(client_file=Path(__file__).parent / 'client' / 'main.py')\n",
        encoding="utf-8",
    )
    (proj_2d / "pyfront.toml").write_text(
        '[app]\nname = "live-2d"\nclient_entry = "client/main.py"\n'
        '[runtime]\nthree = "auto"\n[client]\ndependencies = ["packaging"]\n',
        encoding="utf-8",
    )

    # 1. Live online `pyfront setup` fetches Pyodide + packaging wheel, skips Three.js
    rep1 = json.loads(_run([cli, "setup", "--yes", "--json"], cwd=proj_2d, env=env).stdout)
    print(f"[K1.3.1] rep1={json.dumps(rep1)}")
    assert rep1["ok"] is True and rep1["ready"] is True
    r1 = {r["name"]: r for r in rep1["resources"]}
    assert r1["pyodide"]["downloaded"] is True
    assert r1["pyodide"]["verified"] is True
    assert r1["pyodide"]["verification_method"] == "sha256"
    assert r1["three"]["state"] == "skipped"
    assert r1["client_packages"]["downloaded"] is True
    assert r1["client_packages"]["verified"] is True
    lock_file = proj_2d / "pyfront.lock.json"
    assert lock_file.is_file()
    lock_data = json.loads(lock_file.read_text(encoding="utf-8"))
    print(f"[K1.3.1] lockfile={json.dumps(lock_data)}")
    verify_pyodide = _run([cli, "runtime", "verify"], cwd=proj_2d, env=env)
    print(f"[K1.3.1] runtime_verify_pyodide={verify_pyodide.stdout.strip()}")

    # 2. `pyfront doctor --json` passes on provisioned project
    doc_rep = json.loads(_run([cli, "doctor", "--json"], cwd=proj_2d, env=env).stdout)
    print(f"[K1.3.1] doctor_online={json.dumps(doc_rep)}")
    assert doc_rep["ok"] is True and doc_rep["ready"] is True

    # 3. Repeated `pyfront setup` reuses warm caches cleanly
    rep2 = json.loads(_run([cli, "setup", "--json"], cwd=proj_2d, env=env).stdout)
    print(f"[K1.3.1] rep2={json.dumps(rep2)}")
    r2 = {r["name"]: r for r in rep2["resources"]}
    assert r2["pyodide"]["reused"] is True and r2["pyodide"]["downloaded"] is False
    assert r2["pyodide"]["verification_method"] == "fast_cache_check"
    assert r2["client_packages"]["reused"] is True
    assert r2["client_packages"]["downloaded"] is False

    # 4. Strict offline mode succeeds with broken proxy + poisoned urlopen
    # confirming zero outbound network attempts
    off_env = dict(env)
    off_env["HTTP_PROXY"] = "http://127.0.0.1:1"
    off_env["HTTPS_PROXY"] = "http://127.0.0.1:1"
    off_env["NO_PROXY"] = ""
    rep_off = json.loads(
        _run([cli, "setup", "--offline", "--json"], cwd=proj_2d, env=off_env).stdout
    )
    print(f"[K1.3.1] rep_off={json.dumps(rep_off)}")
    assert rep_off["ok"] is True and rep_off["ready"] is True
    doc_off = json.loads(_run([cli, "doctor", "--json"], cwd=proj_2d, env=off_env).stdout)
    print(f"[K1.3.1] doctor_offline={json.dumps(doc_off)}")
    assert doc_off["ok"] is True and doc_off["ready"] is True

    poison_setup_script = (
        "import sys, urllib.request; from pyfront.cli import main; "
        "urllib.request.urlopen = lambda *a, **k: (_ for _ in ()).throw("
        "AssertionError('UNEXPECTED_OUTBOUND_NETWORK_CALL')); "
        "sys.exit(main(['setup', '--offline', '--json']))"
    )
    poison_ok = _run([str(vpy), "-c", poison_setup_script], cwd=proj_2d, env=off_env)
    rep_poison_ok = json.loads(poison_ok.stdout)
    assert rep_poison_ok["ok"] is True and rep_poison_ok["ready"] is True
    print("[K1.3.1] offline_zero_network_warm=verified")

    # 4b. Offline missing-resource failure proves clean failure without CDN fallback
    empty_cache = (tmp_path / "empty_offline_cache").resolve()
    empty_cache.mkdir(parents=True, exist_ok=True)
    empty_off_env = dict(off_env)
    empty_off_env["LOCALAPPDATA"] = str(empty_cache)
    empty_off_env["XDG_CACHE_HOME"] = str(empty_cache)
    missing_proc = subprocess.run(
        [str(vpy), "-c", poison_setup_script],
        cwd=proj_2d,
        env=empty_off_env,
        text=True,
        capture_output=True,
        check=False,
    )
    assert missing_proc.returncode == 1
    assert "UNEXPECTED_OUTBOUND_NETWORK_CALL" not in missing_proc.stderr
    rep_off_missing = json.loads(missing_proc.stdout)
    print(f"[K1.3.1] rep_off_missing={json.dumps(rep_off_missing)}")
    assert rep_off_missing["ok"] is False and rep_off_missing["ready"] is False
    assert len(rep_off_missing["errors"]) >= 1

    # 5. 3D app provisions Three.js 0.187.0 automatically while reusing Pyodide
    proj_3d = work_dir / "app_3d"
    proj_3d.mkdir()
    (proj_3d / "client").mkdir()
    (proj_3d / "client" / "main.py").write_text("from pyfront import View3D\n", encoding="utf-8")
    (proj_3d / "pyfront.toml").write_text(
        '[app]\nname = "live-3d"\nclient_entry = "client/main.py"\n[runtime]\nthree = "auto"\n',
        encoding="utf-8",
    )
    rep3d = json.loads(_run([cli, "setup", "--yes", "--json"], cwd=proj_3d, env=env).stdout)
    print(f"[K1.3.1] rep3d={json.dumps(rep3d)}")
    assert rep3d["ok"] is True and rep3d["ready"] is True
    r3d = {r["name"]: r for r in rep3d["resources"]}
    assert r3d["pyodide"]["reused"] is True
    assert r3d["three"]["downloaded"] is True
    assert r3d["three"]["verified"] is True
    assert r3d["three"]["verification_method"] == "sha256"
    verify_three = _run([cli, "runtime", "verify", "--three"], cwd=proj_3d, env=env)
    print(f"[K1.3.1] runtime_verify_three={verify_three.stdout.strip()}")

    # 6. Verify minimal app health endpoint serves from installed isolated wheel
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        port = int(s.getsockname()[1])
    proc = subprocess.Popen(
        [str(vpy), "-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=proj_2d,
        env=off_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        deadline = time.monotonic() + 15.0
        healthy = False
        health_payload: dict[str, object] | None = None
        while time.monotonic() < deadline:
            try:
                resp = httpx.get(f"http://127.0.0.1:{port}/_pyfront/health", timeout=0.5)
                if resp.status_code == 200:
                    health_payload = resp.json()
                    healthy = True
                    break
            except httpx.HTTPError:
                time.sleep(0.1)
        assert healthy and health_payload is not None
        print(f"[K1.3.1] health_status=200 payload={json.dumps(health_payload)}")
    finally:
        proc.terminate()
        proc.wait(timeout=5)
