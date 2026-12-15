"""Offline CLI integration tests for PyFront K1.2 (`setup`, `dev`, `doctor`, templates, brand)."""

from __future__ import annotations

import base64
import gzip
import hashlib
import importlib
import importlib.util
import io
import json
import re
import tarfile
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

import pytest

from pyfront.browser_runtime import assets as assets_mod
from pyfront.cli import doctor as doctor_mod
from pyfront.cli.main import main as cli_main
from pyfront.cli.templates import TEMPLATE_NAMES
from pyfront.deps import load_pyfront_toml
from pyfront.provisioning import ProvisionReport

cli_mod = importlib.import_module("pyfront.cli.main")


def _build_tgz_bytes(files: dict[str, bytes]) -> tuple[bytes, str]:
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0) as gz, tarfile.open(
        fileobj=gz, mode="w"
    ) as tf:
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
        zf.writestr(f"{dist_name}/__init__.py", "def ok(): return 'ok'\n")
        zf.writestr(f"{dist_info}/RECORD", "")
    raw = buf.getvalue()
    return fname, raw, hashlib.sha256(raw).hexdigest()


class _FakeHTTPResponse:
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

    def __enter__(self) -> _FakeHTTPResponse:
        return self

    def __exit__(self, _t: Any, _v: Any, _tb: Any) -> None:
        return None


def _setup_mock_env(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> tuple[dict[str, Any], list[str]]:
    wheel_name, wheel_bytes, wheel_sha = _make_wheel_bytes()
    pyodide_lock_obj = {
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
        "pyodide-lock.json": json.dumps(pyodide_lock_obj).encode("utf-8"),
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
    monkeypatch.setattr(
        assets_mod, "_REQUIRED_THREE_FILES", tuple(assets_mod.THREE_FILE_SHA256)
    )
    monkeypatch.setattr(assets_mod, "THREE_TARBALL_SHA512_B64", three_sha512)

    cache_root = (tmp_path / "user_cache").resolve()
    monkeypatch.setenv("LOCALAPPDATA", str(cache_root))
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache_root))
    monkeypatch.delenv("PYFRONT_PYODIDE_DIR", raising=False)
    monkeypatch.delenv("PYFRONT_THREE_DIR", raising=False)

    urls_hit: list[str] = []

    def fake_urlopen(req: Any, timeout: float = 30.0) -> _FakeHTTPResponse:
        url = req.full_url if hasattr(req, "full_url") else str(req)
        urls_hit.append(url)
        if url == assets_mod.PYODIDE_TARBALL_URL:
            return _FakeHTTPResponse(py_tgz)
        if url == assets_mod.THREE_TARBALL_URL:
            return _FakeHTTPResponse(three_tgz)
        if url.endswith(wheel_name):
            return _FakeHTTPResponse(wheel_bytes)
        raise AssertionError(f"Unexpected URL: {url}")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    return (
        {
            "cache_root": cache_root,
            "wheel_name": wheel_name,
            "wheel_bytes": wheel_bytes,
            "py_tgz": py_tgz,
            "three_tgz": three_tgz,
        },
        urls_hit,
    )


def _create_sample_project(
    root: Path,
    *,
    deps: str = '["tinyfmt==1.2.0"]',
    three_setting: str | None = None,
    server_deps: str = "[]",
    client_code: str = "import pyfront as pf\ndef home(): return pf.Text('hi')\n",
) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "client").mkdir(exist_ok=True)
    (root / "client" / "main.py").write_text(client_code, encoding="utf-8")
    (root / "app.py").write_text(
        "import pyfront as pf\nfrom pathlib import Path\n"
        "app = pf.App(client_file=Path(__file__).parent / 'client' / 'main.py')\n",
        encoding="utf-8",
    )
    three_line = ""
    if three_setting is not None:
        three_line = f"\nthree = {three_setting}"
    (root / "pyfront.toml").write_text(
        f"""[app]
name = "sample"
client_entry = "client/main.py"

[runtime]
python = "3.14"
engine = "pyodide"
version = "314.0.8"{three_line}

[client]
dependencies = {deps}

[server]
dependencies = {server_deps}
""",
        encoding="utf-8",
    )
    return root


# ---------------------------------------------------------------------------
# 1. `pyfront setup` CLI tests
# ---------------------------------------------------------------------------


def test_cli_setup_discovery_flags_json_offline_locked_frozen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _env, urls = _setup_mock_env(monkeypatch, tmp_path)

    # Missing config fails cleanly and does not create pyfront.toml
    no_cfg = tmp_path / "empty_dir"
    no_cfg.mkdir()
    monkeypatch.chdir(no_cfg)
    assert cli_main(["setup"]) == 1
    assert not (no_cfg / "pyfront.toml").exists()
    capsys.readouterr()

    # Invalid flag combination (--locked + --frozen) rejected
    assert cli_main(["setup", "--locked", "--frozen"]) == 1
    assert "mutually exclusive" in capsys.readouterr().err

    # Default CWD discovery + --json pure JSON output
    p1 = _create_sample_project(tmp_path / "p1")
    monkeypatch.chdir(p1)
    assert cli_main(["setup", "--json"]) == 0
    out_json = json.loads(capsys.readouterr().out)
    assert out_json["ok"] is True
    assert out_json["ready"] is True
    res_map = {r["name"]: r for r in out_json["resources"]}
    assert res_map["pyodide"]["state"] == "downloaded"
    assert res_map["three"]["state"] == "skipped"
    assert res_map["client_packages"]["state"] == "downloaded"
    assert (p1 / "pyfront.lock.json").is_file()

    # --offline succeeds cleanly on warm cache with ZERO network calls
    urls.clear()
    assert cli_main(["setup", "--offline", "--json"]) == 0
    off_json = json.loads(capsys.readouterr().out)
    assert off_json["ok"] is True
    assert urls == []

    # --with-three prepares Three.js explicitly
    assert cli_main(["setup", "--with-three", "--json"]) == 0
    three_json = json.loads(capsys.readouterr().out)
    assert {r["name"]: r for r in three_json["resources"]}["three"]["state"] == "downloaded"

    # Explicit target + --config + --project + --all + --force + --yes
    p2 = _create_sample_project(tmp_path / "p2")
    alt_cfg = tmp_path / "alt" / "custom.toml"
    alt_cfg.parent.mkdir(parents=True)
    alt_cfg.write_text((p2 / "pyfront.toml").read_text(encoding="utf-8"), encoding="utf-8")
    urls.clear()
    assert (
        cli_main(["setup", str(p2), "--config", str(alt_cfg), "--all", "--project", "--yes"]) == 0
    )
    capsys.readouterr()
    assert (p2 / ".pyfront" / "runtime" / "pyodide" / "314.0.8").is_dir()
    assert (p2 / ".pyfront" / "runtime" / "three" / "0.187.0").is_dir()
    assert (p2 / ".pyfront" / "packages" / "314.0.8").is_dir()

    urls.clear()
    assert cli_main(["setup", str(p2), "--project", "--force", "--yes"]) == 0
    capsys.readouterr()
    assert assets_mod.PYODIDE_TARBALL_URL in urls

    # Locked passes when fresh, fails when drifted without mutating lockfile
    assert cli_main(["setup", str(p1), "--locked", "--offline"]) == 0
    capsys.readouterr()

    orig_lock = (p1 / "pyfront.lock.json").read_text(encoding="utf-8")
    (p1 / "pyfront.toml").write_text(
        (p1 / "pyfront.toml").read_text(encoding="utf-8").replace(
            '["tinyfmt==1.2.0"]', '["tinyfmt==1.2.0", "extra"]'
        ),
        encoding="utf-8",
    )
    assert cli_main(["setup", str(p1), "--locked"]) == 1
    assert (p1 / "pyfront.lock.json").read_text(encoding="utf-8") == orig_lock
    capsys.readouterr()

    # Frozen consumes drifted lockfile without rewriting
    assert cli_main(["setup", str(p1), "--frozen", "--offline"]) == 0
    assert (p1 / "pyfront.lock.json").read_text(encoding="utf-8") == orig_lock
    capsys.readouterr()


def test_cli_setup_interactive_confirmation_and_skip_on_warm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _env, urls = _setup_mock_env(monkeypatch, tmp_path)
    p = _create_sample_project(tmp_path / "tty_proj", deps="[]")
    monkeypatch.chdir(p)

    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setattr(cli_mod.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(cli_mod.sys.stdout, "isatty", lambda: True)

    # Declining interactive prompt cancels before downloading anything
    monkeypatch.setattr("builtins.input", lambda _prompt="": "n")
    assert cli_main(["setup"]) == 1
    assert urls == []

    # `--yes` suppresses prompt on interactive TTY
    assert cli_main(["setup", "--yes"]) == 0
    assert len(urls) == 1

    # Warm cache does NOT prompt even without `--yes`
    urls.clear()

    def forbid_prompt(_prompt: str = "") -> str:
        raise AssertionError("Should not prompt on warm verified cache!")

    monkeypatch.setattr("builtins.input", forbid_prompt)
    assert cli_main(["setup"]) == 0
    assert urls == []


# ---------------------------------------------------------------------------
# 2. `pyfront dev` CLI integration tests
# ---------------------------------------------------------------------------


def test_cli_dev_auto_setup_warm_offline_locked_frozen_and_guards(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _env, urls = _setup_mock_env(monkeypatch, tmp_path)

    uvicorn_calls: list[dict[str, Any]] = []

    def fake_uvicorn_run(app_or_target: Any, **kwargs: Any) -> None:
        uvicorn_calls.append({"target": app_or_target, **kwargs})

    monkeypatch.setattr(cli_mod.uvicorn, "run", fake_uvicorn_run)

    proj = _create_sample_project(tmp_path / "dev_proj")
    monkeypatch.chdir(proj)
    monkeypatch.delitem(cli_mod.sys.modules, "app", raising=False)

    # Mutual exclusion check
    assert cli_main(["dev", "app:app", "--locked", "--frozen"]) == 1
    assert uvicorn_calls == []
    capsys.readouterr()

    # `--no-auto-setup` fails before Uvicorn starts when cache missing, 0 HTTP & 0 lock writes
    assert cli_main(["dev", "app:app", "--no-auto-setup"]) == 1
    assert uvicorn_calls == []
    assert urls == []
    assert not (proj / "pyfront.lock.json").exists()
    capsys.readouterr()

    # `--offline` fails before Uvicorn starts when cache missing, 0 HTTP
    assert cli_main(["dev", "app:app", "--offline"]) == 1
    assert uvicorn_calls == []
    assert urls == []
    capsys.readouterr()

    # Cold auto-setup provisions Pyodide + package cache + lockfile and launches Uvicorn
    monkeypatch.delitem(cli_mod.sys.modules, "app", raising=False)
    assert cli_main(["dev", "app:app", "--host", "0.0.0.0", "--port", "9012"]) == 0
    assert len(uvicorn_calls) == 1
    assert uvicorn_calls[0]["host"] == "0.0.0.0"
    assert uvicorn_calls[0]["port"] == 9012
    assert len(urls) == 2
    assert (proj / "pyfront.lock.json").is_file()
    out1 = capsys.readouterr().out
    assert "[download]" in out1 and "Starting PyFront at http://0.0.0.0:9012" in out1

    # Warm reuse: ZERO network calls, concise `[cache]` + `[ready]` output
    urls.clear()
    uvicorn_calls.clear()
    assert cli_main(["dev", "app:app"]) == 0
    assert urls == []
    assert len(uvicorn_calls) == 1
    out2 = capsys.readouterr().out
    assert "[cache]" in out2 and "No downloads required" in out2

    # `--offline` and `--no-auto-setup` succeed cleanly when warm
    uvicorn_calls.clear()
    assert cli_main(["dev", "app:app", "--offline"]) == 0
    assert cli_main(["dev", "app:app", "--no-auto-setup"]) == 0
    assert len(uvicorn_calls) == 2
    capsys.readouterr()

    # `--locked` succeeds when fresh; stale lockfile fails before Uvicorn without rewriting
    uvicorn_calls.clear()
    assert cli_main(["dev", "app:app", "--locked"]) == 0
    assert len(uvicorn_calls) == 1

    orig_lock = (proj / "pyfront.lock.json").read_text(encoding="utf-8")
    (proj / "pyfront.toml").write_text(
        (proj / "pyfront.toml").read_text(encoding="utf-8").replace(
            '["tinyfmt==1.2.0"]', '["tinyfmt==1.2.0", "extra"]'
        ),
        encoding="utf-8",
    )
    uvicorn_calls.clear()
    assert cli_main(["dev", "app:app", "--locked"]) == 1
    assert uvicorn_calls == []
    assert cli_main(["dev", "app:app"]) == 1
    assert uvicorn_calls == []
    assert (proj / "pyfront.lock.json").read_text(encoding="utf-8") == orig_lock

    # `--frozen` starts cleanly using existing lockfile without rewriting
    assert cli_main(["dev", "app:app", "--frozen", "--offline"]) == 0
    assert len(uvicorn_calls) == 1
    assert (proj / "pyfront.lock.json").read_text(encoding="utf-8") == orig_lock


def test_cli_dev_three_override_host_failure_and_reload_behavior(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _env, urls = _setup_mock_env(monkeypatch, tmp_path)
    uvicorn_calls: list[dict[str, Any]] = []
    monkeypatch.setattr(
        cli_mod.uvicorn, "run", lambda tgt, **kw: uvicorn_calls.append({"tgt": tgt, **kw})
    )

    # 1. Missing host [server].dependencies blocks Uvicorn and never calls pip/uv
    bad_host = _create_sample_project(
        tmp_path / "bad_host",
        deps="[]",
        server_deps='["missing-server-pkg-k12>=1.0"]',
    )
    monkeypatch.chdir(bad_host)
    monkeypatch.delitem(cli_mod.sys.modules, "app", raising=False)
    assert cli_main(["dev", "app:app"]) == 1
    err = capsys.readouterr().err
    assert "PyFront could not start." in err
    assert "missing-server-pkg-k12>=1.0" in err
    assert "uv sync" in err
    assert "PyFront did not modify your Python environment." in err
    assert uvicorn_calls == []
    assert urls == []  # Blocked before downloading Pyodide!

    # 2. Auto Three.js detection on 3D project
    proj_3d = _create_sample_project(
        tmp_path / "proj_3d",
        deps="[]",
        client_code="from pyfront import View3D\ndef home(): return View3D()\n",
    )
    monkeypatch.chdir(proj_3d)
    monkeypatch.delitem(cli_mod.sys.modules, "app", raising=False)
    assert cli_main(["dev", "app:app"]) == 0
    assert assets_mod.THREE_TARBALL_URL in urls
    capsys.readouterr()

    # 3. `--with-three` overrides `[runtime].three = false` transparently
    proj_override = _create_sample_project(
        tmp_path / "proj_override",
        deps="[]",
        three_setting="false",
    )
    monkeypatch.chdir(proj_override)
    monkeypatch.delitem(cli_mod.sys.modules, "app", raising=False)
    assert cli_main(["dev", "app:app", "--with-three"]) == 0
    out_ov = capsys.readouterr().out
    assert "overrides [runtime].three = false" in out_ov

    # 4. `--reload` triggers provisioning at most ONCE in parent and skips parent app import
    counter_proj = _create_sample_project(tmp_path / "reload_proj", deps="[]")
    (counter_proj / "app.py").write_text(
        "import pyfront as pf\nfrom pathlib import Path\n"
        "Path('import_hits.log').write_text('imported', encoding='utf-8')\n"
        "app = pf.App(client_file=Path(__file__).parent / 'client' / 'main.py')\n",
        encoding="utf-8",
    )
    prov_calls = {"count": 0}
    real_provision = cli_mod.provision_project

    def counted_provision(*args: Any, **kwargs: Any) -> ProvisionReport:
        prov_calls["count"] += 1
        return real_provision(*args, **kwargs)

    monkeypatch.setattr(cli_mod, "provision_project", counted_provision)
    uvicorn_calls.clear()
    monkeypatch.chdir(counter_proj)
    monkeypatch.delitem(cli_mod.sys.modules, "app", raising=False)
    assert cli_main(["dev", "app:app", "--reload"]) == 0
    assert prov_calls["count"] == 1
    assert not (counter_proj / "import_hits.log").exists()
    assert len(uvicorn_calls) == 1
    assert uvicorn_calls[0]["tgt"] == "app:app"
    assert uvicorn_calls[0]["reload"] is True


# ---------------------------------------------------------------------------
# 3. Upgraded read-only `pyfront doctor` tests
# ---------------------------------------------------------------------------


def test_doctor_comprehensive_read_only_checks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _env, urls = _setup_mock_env(monkeypatch, tmp_path)

    # Prepare one clean shared cache setup (with Three.js also cached cleanly in test cache)
    proj = _create_sample_project(tmp_path / "doc_proj", deps='["tinyfmt==1.2.0"]')
    assert cli_main(["setup", str(proj), "--all", "--yes"]) == 0
    capsys.readouterr()

    py_dir = assets_mod.default_user_cache_dir()
    three_dir = assets_mod.default_three_cache_dir()
    # Point doctor resolution deterministically to our test user cache
    monkeypatch.setenv("PYFRONT_PYODIDE_DIR", str(py_dir))
    monkeypatch.setenv("PYFRONT_THREE_DIR", str(three_dir))

    # Guard network AND lockfile mtime to verify doctor is strictly read-only
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("doctor must never hit network")),
    )
    lock_before = (proj / "pyfront.lock.json").read_text(encoding="utf-8")

    # 1. Clean 2D project passes WITHOUT needing Three.js
    monkeypatch.chdir(proj)
    assert cli_main(["doctor", "--json"]) == 0
    rep_ok = json.loads(capsys.readouterr().out)
    assert rep_ok["ok"] is True
    assert rep_ok["ready"] is True
    by_name = {c["name"]: c for c in rep_ok["checks"]}
    assert by_name["Three.js 3D runtime"]["status"] == "OK"
    assert by_name["Provisioning readiness"]["status"] == "OK"
    assert (proj / "pyfront.lock.json").read_text(encoding="utf-8") == lock_before
    assert urls  # initial setup only; zero additional calls

    # 1b. Clean 2D project also passes with OK status when Three.js is completely absent
    monkeypatch.setattr(doctor_mod, "resolve_three_dir", lambda *_a, **_kw: None)
    assert cli_main(["doctor", "--json"]) == 0
    rep_no_three = json.loads(capsys.readouterr().out)
    assert rep_no_three["ok"] is True
    assert "not required" in (
        {c["name"]: c for c in rep_no_three["checks"]}["Three.js 3D runtime"]["detail"].lower()
    )

    # 2. Missing Pyodide
    monkeypatch.delenv("PYFRONT_PYODIDE_DIR", raising=False)
    monkeypatch.setattr(doctor_mod, "resolve_pyodide_dir", lambda *_a, **_kw: None)
    assert cli_main(["doctor", "--config", str(proj / "pyfront.toml"), "--json"]) == 1
    rep_miss = json.loads(capsys.readouterr().out)
    assert {c["name"]: c for c in rep_miss["checks"]}["Pyodide runtime"]["status"] == "ERROR"

    # Restore resolve_pyodide_dir
    monkeypatch.setattr(doctor_mod, "resolve_pyodide_dir", lambda *_a, **_kw: py_dir)

    # 3. Missing Three.js when project uses View3D -> ERROR
    (proj / "client" / "main.py").write_text("from pyfront import View3D\n", encoding="utf-8")
    monkeypatch.setattr(doctor_mod, "resolve_three_dir", lambda *_a, **_kw: None)
    assert cli_main(["doctor", "--config", str(proj / "pyfront.toml"), "--json"]) == 1
    rep_tmiss = json.loads(capsys.readouterr().out)
    assert {c["name"]: c for c in rep_tmiss["checks"]}["Three.js 3D runtime"]["status"] == "ERROR"
    (proj / "client" / "main.py").write_text("import pyfront as pf\n", encoding="utf-8")

    # 4. Corrupt runtime manifest -> ERROR
    man_file = py_dir / assets_mod.PYODIDE_MANIFEST_FILENAME
    orig_man = man_file.read_text(encoding="utf-8")
    man_file.write_text("{broken-json", encoding="utf-8")
    assert cli_main(["doctor", "--config", str(proj / "pyfront.toml"), "--json"]) == 1
    rep_man = json.loads(capsys.readouterr().out)
    assert {c["name"]: c for c in rep_man["checks"]}["Runtime checksums"]["status"] == "ERROR"
    man_file.write_text(orig_man, encoding="utf-8")

    # 5. Lockfile drift + missing wheel + missing host dependency
    orig_toml = (proj / "pyfront.toml").read_text(encoding="utf-8")
    (proj / "pyfront.toml").write_text(
        orig_toml.replace('["tinyfmt==1.2.0"]', '["tinyfmt==1.2.0", "extra"]').replace(
            "dependencies = []", 'dependencies = ["missing-srv-pkg>=1.0"]'
        ),
        encoding="utf-8",
    )
    assert cli_main(["doctor", "--config", str(proj / "pyfront.toml"), "--json"]) == 1
    rep_drift = json.loads(capsys.readouterr().out)
    drift_map = {c["name"]: c for c in rep_drift["checks"]}
    assert drift_map["Dependency lockfile"]["status"] == "ERROR"
    assert "drift" in drift_map["Dependency lockfile"]["detail"].lower()
    assert drift_map["Host Python dependencies"]["status"] == "ERROR"
    assert (proj / "pyfront.lock.json").read_text(encoding="utf-8") == lock_before

    # Restore valid toml, then delete wheel -> missing browser dep ERROR
    (proj / "pyfront.toml").write_text(orig_toml, encoding="utf-8")
    whl_path = (
        assets_mod.Path(assets_mod.default_user_cache_dir()).parents[2]
        / "packages"
        / "314.0.8"
        / "tinyfmt-1.2.0-py3-none-any.whl"
    )
    whl_path.unlink()
    assert cli_main(["doctor", "--config", str(proj / "pyfront.toml"), "--json"]) == 1
    rep_wmiss = json.loads(capsys.readouterr().out)
    assert (
        {c["name"]: c for c in rep_wmiss["checks"]}["Client dependency cache"]["status"]
        == "ERROR"
    )

    # 6. Missing optional Playwright -> WARN (still ready=True if everything else passes)
    proj_clean = _create_sample_project(tmp_path / "pw_warn_proj", deps="[]")
    real_find_spec = importlib.util.find_spec
    monkeypatch.setattr(
        doctor_mod.importlib.util,
        "find_spec",
        lambda name, *a, **kw: None if name == "playwright" else real_find_spec(name, *a, **kw),
    )
    assert cli_main(["doctor", "--config", str(proj_clean / "pyfront.toml"), "--json"]) == 0
    rep_pw = json.loads(capsys.readouterr().out)
    assert rep_pw["ok"] is True
    assert {c["name"]: c for c in rep_pw["checks"]}["Browser E2E tooling"]["status"] == "WARN"


# ---------------------------------------------------------------------------
# 4. Templates & Brand Integration verification
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("template_name", TEMPLATE_NAMES)
def test_templates_teach_auto_first_run_workflow(tmp_path: Path, template_name: str) -> None:
    proj = tmp_path / f"tpl_{template_name}"
    assert cli_main(["create", str(proj), "--template", template_name]) == 0
    cfg = load_pyfront_toml(proj / "pyfront.toml")
    assert cfg.runtime.three == "auto"
    readme = (proj / "README.md").read_text(encoding="utf-8")
    assert "pyfront dev app:app" in readme
    assert "pyfront setup" in readme
    assert "pyfront runtime fetch" not in readme


def test_brand_assets_copied_faithfully_and_excluded_from_wheel() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    src_dir = repo_root / "pyfront_brand_assets"
    dst_dir = repo_root / "docs" / "assets" / "brand"
    canonical_sha256: dict[str, str] = {
        "pyfront-horizontal-black-transparent.png": (
            "50304fbab9e3728b03ab19b066c73b6ff5467f9507c18ccb5c04baa9b87e6aff"
        ),
        "pyfront-horizontal-white-transparent.png": (
            "035d356fb9fb39c509a7b17b1d49bc60bccf20cc44a636e5536ea4d093037c7c"
        ),
        "pyfront-symbol-black-transparent.png": (
            "5d17ef064d68c9b1aea22b1c10a822a2f6370e994ebf88972d410f98e3b5ab40"
        ),
        "pyfront-symbol-white-transparent.png": (
            "9fea98ebae667de26969bcd65edadb23703180bc8d458a5150a26c3573d701af"
        ),
    }

    has_local_source = src_dir.is_dir()
    for fname, expected_digest in canonical_sha256.items():
        dst = dst_dir / fname
        assert dst.is_file(), f"Missing canonical brand asset: {dst}"
        dst_digest = hashlib.sha256(dst.read_bytes()).hexdigest()
        assert dst_digest == expected_digest

        # Untracked `pyfront_brand_assets/` exists only in local dev workspaces, not clean CI.
        if has_local_source:
            src = src_dir / fname
            assert src.is_file()
            assert hashlib.sha256(src.read_bytes()).hexdigest() == dst_digest

    # Check relative image paths in README.md and docs/INDEX.md resolve on disk
    readme_txt = (repo_root / "README.md").read_text(encoding="utf-8")
    for rel in re.findall(r'(?:src|srcset)="([^"]+)"', readme_txt):
        assert (repo_root / rel).is_file(), f"Broken image link in README.md: {rel}"

    index_txt = (repo_root / "docs" / "INDEX.md").read_text(encoding="utf-8")
    for rel in re.findall(r'(?:src|srcset)="([^"]+)"', index_txt):
        assert (repo_root / "docs" / rel).is_file(), f"Broken image link in docs/INDEX.md: {rel}"

    # Brand images must not be inside Python package runtime tree
    pkg_dir = repo_root / "packages" / "python" / "pyfront"
    assert not list(pkg_dir.rglob("*pyfront-horizontal*"))
    assert not list(pkg_dir.rglob("*pyfront-symbol*"))
    assert not list(pkg_dir.rglob("*pyfront-repo-banner*"))
