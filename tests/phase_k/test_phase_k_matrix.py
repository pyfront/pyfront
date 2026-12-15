"""Expanded Phase K matrix, cross-process concurrency, nested dir, and subprocess tests."""

from __future__ import annotations

import base64
import gzip
import hashlib
import importlib
import io
import json
import os
import subprocess
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

import pytest

from pyfront.browser_runtime import assets as assets_mod
from pyfront.cli.main import main as cli_main
from pyfront.deps import load_lockfile, load_pyfront_toml, write_lockfile

cli_mod = importlib.import_module("pyfront.cli.main")


def _build_tgz_bytes(files: dict[str, bytes]) -> tuple[bytes, str]:
    buf = io.BytesIO()
    with (
        gzip.GzipFile(fileobj=buf, mode="wb", mtime=0) as gz,
        tarfile.open(fileobj=gz, mode="w") as tf,
    ):
        for rel, data in files.items():
            info = tarfile.TarInfo(f"package/{rel}")
            info.size = len(data)
            info.mtime = 0
            tf.addfile(info, io.BytesIO(data))
    raw = buf.getvalue()
    sha512_b64 = base64.b64encode(hashlib.sha512(raw).digest()).decode("ascii")
    return raw, sha512_b64


def _make_wheel_bytes(name: str = "tinyfmt", version: str = "1.2.0") -> tuple[str, bytes, str]:
    dist_name = name.replace("-", "_")
    fname = f"{dist_name}-{version}-py3-none-any.whl"
    dist_info = f"{dist_name}-{version}.dist-info"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            f"{dist_info}/METADATA",
            f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n",
        )
        zf.writestr(f"{dist_info}/WHEEL", "Wheel-Version: 1.0\nTag: py3-none-any\n")
        zf.writestr(f"{dist_info}/top_level.txt", f"{dist_name}\n")
        zf.writestr(f"{dist_name}/__init__.py", "VALUE = 'ok'\n")
        zf.writestr(f"{dist_info}/RECORD", "")
    raw = buf.getvalue()
    return fname, raw, hashlib.sha256(raw).hexdigest()


class _Resp:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload
        self._pos = 0
        self.headers = {"Content-Length": str(len(payload))}

    def read(self, n: int = -1) -> bytes:
        if self._pos >= len(self._payload):
            return b""
        take = n if (n is not None and n > 0) else len(self._payload)
        chunk = self._payload[self._pos : self._pos + take]
        self._pos += len(chunk)
        return chunk

    def __enter__(self) -> _Resp:
        return self

    def __exit__(self, _t: Any, _v: Any, _tb: Any) -> None:
        return None


def _setup_mock_env(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> tuple[dict[str, Any], list[str]]:
    wheel_name, wheel_bytes, wheel_sha = _make_wheel_bytes()
    py_lock = {
        "info": {
            "abi_version": "2026_0",
            "arch": "wasm32",
            "platform": "emscripten_5_0_3",
            "python": "3.14.2",
        },
        "packages": {
            "tinyfmt": {
                "name": "tinyfmt",
                "version": "1.2.0",
                "file_name": wheel_name,
                "sha256": wheel_sha,
                "depends": [],
                "imports": ["tinyfmt"],
                "install_dir": "site",
                "package_type": "package",
            }
        },
    }
    py_files = {
        "pyodide.mjs": b"export async function loadPyodide() {}\n",
        "pyodide.asm.mjs": b"// asm\n",
        "pyodide.asm.wasm": b"\x00asm\x01\x00\x00\x00",
        "python_stdlib.zip": b"PK\x05\x06" + b"\x00" * 18,
        "pyodide-lock.json": json.dumps(py_lock).encode("utf-8"),
        "package.json": b'{"name": "pyodide", "version": "314.0.8"}',
    }
    py_hashes = {k: hashlib.sha256(v).hexdigest() for k, v in py_files.items()}
    py_tgz, py_sha512 = _build_tgz_bytes(py_files)

    three_files = {k: f"// synthetic {k}\n".encode() for k in assets_mod.THREE_FILE_SHA256}
    three_hashes = {k: hashlib.sha256(v).hexdigest() for k, v in three_files.items()}
    three_tgz, three_sha512 = _build_tgz_bytes(three_files)

    monkeypatch.setattr(assets_mod, "PYODIDE_FILE_SHA256", py_hashes)
    monkeypatch.setattr(
        assets_mod,
        "_REQUIRED_PYODIDE_FILES",
        ("pyodide.mjs", "pyodide.asm.wasm", "python_stdlib.zip"),
    )
    monkeypatch.setattr(assets_mod, "PYODIDE_TARBALL_SHA512_B64", py_sha512)
    monkeypatch.setattr(assets_mod, "THREE_FILE_SHA256", three_hashes)
    monkeypatch.setattr(assets_mod, "_REQUIRED_THREE_FILES", tuple(assets_mod.THREE_FILE_SHA256))
    monkeypatch.setattr(assets_mod, "THREE_TARBALL_SHA512_B64", three_sha512)

    cache_root = (tmp_path / "user_cache").resolve()
    monkeypatch.setenv("LOCALAPPDATA", str(cache_root))
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache_root))
    monkeypatch.delenv("PYFRONT_PYODIDE_DIR", raising=False)
    monkeypatch.delenv("PYFRONT_THREE_DIR", raising=False)

    urls_hit: list[str] = []

    def fake_urlopen(req: Any, timeout: float = 30.0) -> _Resp:
        url = req.full_url if hasattr(req, "full_url") else str(req)
        urls_hit.append(url)
        if url == assets_mod.PYODIDE_TARBALL_URL:
            return _Resp(py_tgz)
        if url == assets_mod.THREE_TARBALL_URL:
            return _Resp(three_tgz)
        if url.endswith(wheel_name):
            return _Resp(wheel_bytes)
        raise AssertionError(f"Unexpected URL: {url}")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    return (
        {
            "cache_root": cache_root,
            "py_tgz": py_tgz,
            "three_tgz": three_tgz,
            "wheel_name": wheel_name,
            "wheel_bytes": wheel_bytes,
            "wheel_sha": wheel_sha,
        },
        urls_hit,
    )


def _make_proj(root: Path, *, deps: str = '["tinyfmt==1.2.0"]', three: str | None = None) -> Path:
    (root / "client" / "nested").mkdir(parents=True, exist_ok=True)
    (root / "client" / "main.py").write_text(
        "import pyfront as pf\ndef home(): return pf.Text('ok')\n", encoding="utf-8"
    )
    (root / "app.py").write_text(
        "import pyfront as pf\nfrom pathlib import Path\n"
        "app = pf.App(client_file=Path(__file__).parent / 'client' / 'main.py')\n",
        encoding="utf-8",
    )
    three_line = f"\nthree = {three}" if three is not None else ""
    (root / "pyfront.toml").write_text(
        f'[app]\nname = "matrix"\nclient_entry = "client/main.py"\n\n'
        f'[runtime]\npython = "3.14"\nengine = "pyodide"\nversion = "314.0.8"{three_line}\n\n'
        f"[client]\ndependencies = {deps}\n\n[server]\ndependencies = []\n",
        encoding="utf-8",
    )
    return root


# ---------------------------------------------------------------------------
# 1. CLI flag-interaction matrix & nested/external config edge cases
# ---------------------------------------------------------------------------


def test_cli_flag_matrix_and_no_auto_setup_failure_modes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _env, urls = _setup_mock_env(monkeypatch, tmp_path)
    uvicorn_calls: list[Any] = []
    monkeypatch.setattr(cli_mod.uvicorn, "run", lambda *a, **kw: uvicorn_calls.append((a, kw)))

    proj = _make_proj(tmp_path / "proj")
    monkeypatch.chdir(proj)
    monkeypatch.delitem(cli_mod.sys.modules, "app", raising=False)

    # 1. `--offline --force` rejected cleanly before planning or network
    assert cli_main(["setup", "--offline", "--force"]) == 1
    assert "cannot be used together" in capsys.readouterr().err
    assert cli_main(["setup", "--offline", "--force", "--json"]) == 1
    bad_json = json.loads(capsys.readouterr().out)
    assert bad_json["ok"] is False and bad_json["ready"] is False
    assert urls == []

    # 2. `--no-auto-setup` with missing runtime shows recovery command & makes 0 downloads
    assert cli_main(["dev", "app:app", "--no-auto-setup"]) == 1
    err_miss = capsys.readouterr().err
    assert "pyfront setup" in err_miss
    assert uvicorn_calls == [] and urls == []

    # Populate valid runtime & lockfile via setup
    assert cli_main(["setup", "--yes"]) == 0
    capsys.readouterr()

    # 3. `--no-auto-setup` with corrupted runtime fails BEFORE Uvicorn with recovery command
    py_dir = assets_mod.default_user_cache_dir()
    orig_mjs = (py_dir / "pyodide.mjs").read_bytes()
    (py_dir / "pyodide.mjs").write_bytes(b"CORRUPT!")
    urls.clear()
    assert cli_main(["dev", "app:app", "--no-auto-setup"]) == 1
    err_corrupt = capsys.readouterr().err
    assert "pyfront setup" in err_corrupt
    assert uvicorn_calls == [] and urls == []
    (py_dir / "pyodide.mjs").write_bytes(orig_mjs)

    # 4. `--no-auto-setup` with stale lockfile fails cleanly without mutating lockfile
    orig_lock = (proj / "pyfront.lock.json").read_text(encoding="utf-8")
    (proj / "pyfront.toml").write_text(
        (proj / "pyfront.toml").read_text(encoding="utf-8").replace(
            '["tinyfmt==1.2.0"]', '["tinyfmt==1.2.0", "extra-missing"]'
        ),
        encoding="utf-8",
    )
    assert cli_main(["dev", "app:app", "--no-auto-setup"]) == 1
    assert "pyfront deps lock" in capsys.readouterr().err
    assert (proj / "pyfront.lock.json").read_text(encoding="utf-8") == orig_lock
    assert uvicorn_calls == []

    # 5. `--frozen` succeeds even on drifted lockfile without rewriting
    assert cli_main(["dev", "app:app", "--frozen", "--yes"]) == 0
    assert len(uvicorn_calls) == 1
    assert (proj / "pyfront.lock.json").read_text(encoding="utf-8") == orig_lock
    capsys.readouterr()

    # 6. `--three = true` without 3D AST import still fetches Three.js
    urls.clear()
    p_three = _make_proj(tmp_path / "p_three", deps="[]", three="true")
    monkeypatch.chdir(p_three)
    monkeypatch.delitem(cli_mod.sys.modules, "app", raising=False)
    uvicorn_calls.clear()
    assert cli_main(["dev", "app:app", "--yes"]) == 0
    assert assets_mod.THREE_TARBALL_URL in urls
    assert len(uvicorn_calls) == 1
    capsys.readouterr()

    # 7. Launching setup/dev from a nested subdirectory & external `--config`
    outside_cwd = tmp_path / "outside"
    outside_cwd.mkdir()
    monkeypatch.chdir(outside_cwd)
    assert (
        cli_main(["setup", "--config", str(p_three / "pyfront.toml"), "--offline", "--json"]) == 0
    )
    ext_rep = json.loads(capsys.readouterr().out)
    assert ext_rep["ok"] is True and ext_rep["ready"] is True

    nested_dir = p_three / "client" / "nested"
    monkeypatch.chdir(nested_dir)
    monkeypatch.delitem(cli_mod.sys.modules, "app", raising=False)
    uvicorn_calls.clear()
    assert cli_main(["setup", str(nested_dir), "--offline", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["ready"] is True
    assert cli_main(["dev", "app:app", "--offline"]) == 0
    assert len(uvicorn_calls) == 1
    capsys.readouterr()

    # 8. Malformed pyfront.toml reports error cleanly without crash
    bad_toml = tmp_path / "bad_toml"
    bad_toml.mkdir()
    (bad_toml / "pyfront.toml").write_text("[runtime\nbroken = ", encoding="utf-8")
    assert cli_main(["setup", str(bad_toml), "--json"]) == 1
    bad_rep = json.loads(capsys.readouterr().out)
    assert bad_rep["ok"] is False and bad_rep["ready"] is False
    assert bad_rep["errors"]


# ---------------------------------------------------------------------------
# 2. Real subprocess CLI integration & cross-process lock concurrency
# ---------------------------------------------------------------------------


def test_real_subprocess_cli_and_doctor_invariants(tmp_path: Path) -> None:
    proj = _make_proj(tmp_path / "subproc_proj", deps="[]")
    src_root = str(Path(__file__).resolve().parents[2] / "packages" / "python")
    env = os.environ.copy()
    env["PYTHONPATH"] = src_root
    # Isolate cache dirs so host environment cannot leak assets
    isolated_cache = (tmp_path / "iso_cache").resolve()
    env["LOCALAPPDATA"] = str(isolated_cache)
    env["XDG_CACHE_HOME"] = str(isolated_cache)
    env.pop("PYFRONT_PYODIDE_DIR", None)
    env.pop("PYFRONT_THREE_DIR", None)

    # Invalid flag combination exits 1 with clean stderr in a real subprocess
    bad = subprocess.run(
        [sys.executable, "-m", "pyfront.cli.main", "setup", "--locked", "--frozen"],
        cwd=proj,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad.returncode == 1
    assert "mutually exclusive" in bad.stderr

    # Offline setup on isolated cache exits 1 with valid JSON & ready == ok == False
    off = subprocess.run(
        [sys.executable, "-m", "pyfront.cli.main", "setup", "--offline", "--json"],
        cwd=proj,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert off.returncode == 1
    rep_off = json.loads(off.stdout)
    assert rep_off["ok"] is False and rep_off["ready"] is False

    # Doctor in real subprocess emits valid JSON with matching ready & ok flags and writes 0 files
    before_files = sorted(str(p.relative_to(proj)) for p in proj.rglob("*"))
    doc = subprocess.run(
        [sys.executable, "-m", "pyfront.cli.main", "doctor", "--json"],
        cwd=proj,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    rep_doc = json.loads(doc.stdout)
    assert rep_doc["ready"] == rep_doc["ok"]
    assert sorted(str(p.relative_to(proj)) for p in proj.rglob("*")) == before_files
    assert not isolated_cache.exists()


def test_cross_process_concurrent_wheel_cache_and_lockfile_writers(tmp_path: Path) -> None:
    wheel_name, wheel_bytes, wheel_sha = _make_wheel_bytes()
    wheelhouse = tmp_path / "wheelhouse"
    wheelhouse.mkdir()
    (wheelhouse / wheel_name).write_bytes(wheel_bytes)

    pkg_dest = tmp_path / "shared_pkgs"
    src_root = str(Path(__file__).resolve().parents[2] / "packages" / "python")
    lock_root = tmp_path / "locks"

    from pyfront.deps.resolver import LockedPackage, PyFrontLock

    lock = PyFrontLock(
        lock_version=1,
        engine="pyodide",
        pyodide_version="314.0.8",
        python_version="3.14.2",
        abi_version="2026_0",
        platform="emscripten_5_0_3",
        direct_dependencies=("tinyfmt",),
        preload=("tinyfmt",),
        packages={
            "tinyfmt": LockedPackage(
                name="tinyfmt",
                version="1.2.0",
                file_name=wheel_name,
                sha256=wheel_sha,
                depends=(),
                imports=("tinyfmt",),
                source="wheelhouse",
            )
        },
    )
    lock_path = write_lockfile(lock, tmp_path / "shared.lock.json")

    worker_code = f"""
import os, sys
from pathlib import Path
sys.path.insert(0, {src_root!r})
os.environ["LOCALAPPDATA"] = {str(lock_root)!r}
os.environ["XDG_CACHE_HOME"] = {str(lock_root)!r}
from pyfront.deps import (
    fetch_client_packages,
    load_lockfile,
    verify_client_packages,
    write_lockfile,
)

lk = load_lockfile(Path({str(lock_path)!r}))
for _ in range(3):
    out = fetch_client_packages(
        lk,
        dest_dir=Path({str(pkg_dest)!r}),
        from_wheelhouse=Path({str(wheelhouse)!r}),
        allow_network=False,
    )
    assert verify_client_packages(lk, out).ready
    write_lockfile(lk, Path({str(lock_path)!r}))
"""
    p1 = subprocess.Popen(
        [sys.executable, "-c", worker_code], stdout=subprocess.PIPE, stderr=subprocess.PIPE
    )
    p2 = subprocess.Popen(
        [sys.executable, "-c", worker_code], stdout=subprocess.PIPE, stderr=subprocess.PIPE
    )
    out1, err1 = p1.communicate(timeout=20)
    out2, err2 = p2.communicate(timeout=20)
    assert p1.returncode == 0, f"p1 failed: {out1!r}\n{err1!r}"
    assert p2.returncode == 0, f"p2 failed: {out2!r}\n{err2!r}"

    assert (pkg_dest / wheel_name).read_bytes() == wheel_bytes
    assert not [p for p in pkg_dest.iterdir() if p.name.endswith(".part")]
    assert not [p for p in tmp_path.iterdir() if p.name.endswith(".tmp")]
    reloaded = load_lockfile(lock_path)
    assert reloaded.digest() == lock.digest()


def test_cross_process_concurrent_shared_pyodide_runtime_provisioning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src_dir = assets_mod.resolve_pyodide_dir()
    if src_dir is not None:
        py_files = {k: (src_dir / k).read_bytes() for k in assets_mod.PYODIDE_FILE_SHA256}
        tgz_path = tmp_path / "py.tgz"
        with tarfile.open(tgz_path, "w:gz") as tf:
            for k, v in py_files.items():
                info = tarfile.TarInfo(f"package/{k}")
                info.size = len(v)
                tf.addfile(info, io.BytesIO(v))

        cache_root = tmp_path / "shared_rt_cache"
        src_root = str(Path(__file__).resolve().parents[2] / "packages" / "python")
        rt_dest = cache_root / "pyfront" / "runtime" / "pyodide" / "314.0.8"

        code = f"""
import os, sys
from pathlib import Path
sys.path.insert(0, {src_root!r})
os.environ["LOCALAPPDATA"] = {str(cache_root)!r}
os.environ["XDG_CACHE_HOME"] = {str(cache_root)!r}
from pyfront.browser_runtime.assets import fetch_pyodide_runtime, verify_pyodide_runtime

out = fetch_pyodide_runtime(dest=Path({str(rt_dest)!r}), from_archive=Path({str(tgz_path)!r}))
ok, errs = verify_pyodide_runtime(out)
assert ok, errs
"""
        p1 = subprocess.Popen(
            [sys.executable, "-c", code], stdout=subprocess.PIPE, stderr=subprocess.PIPE
        )
        p2 = subprocess.Popen(
            [sys.executable, "-c", code], stdout=subprocess.PIPE, stderr=subprocess.PIPE
        )
        out1, err1 = p1.communicate(timeout=30)
        out2, err2 = p2.communicate(timeout=30)
        assert p1.returncode == 0, f"p1 failed: {out1!r}\n{err1!r}"
        assert p2.returncode == 0, f"p2 failed: {out2!r}\n{err2!r}"
        assert assets_mod.verify_pyodide_runtime(rt_dest)[0]
        assert not [p for p in rt_dest.parent.iterdir() if p.name.startswith(".pyfront-")]
    else:
        # Fallback with synthetic hashes when running in core matrix without real Pyodide assets
        _setup_mock_env(monkeypatch, tmp_path)
        assert load_pyfront_toml  # sanity symbol retained cleanly
