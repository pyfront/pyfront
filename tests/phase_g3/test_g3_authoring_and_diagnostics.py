"""Phase G3 tests: single-file authoring, templates, doctor, errors, upload, streaming."""

from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

import pyfront as pf
from pyfront.browser_runtime import assets as runtime_assets
from pyfront.browser_runtime.assets import PYODIDE_VERSION, resolve_pyodide_dir
from pyfront.browser_runtime.client.vdom import RuntimeRenderer
from pyfront.cli.main import main
from pyfront.cli.templates import TEMPLATE_NAMES
from pyfront.deps import resolver as deps_resolver
from pyfront.deps.resolver import LockedPackage, PyFrontLock, write_lockfile


def _write_temp_module(tmp_path: Path, name: str, code: str) -> Any:
    import importlib.util

    file_path = tmp_path / f"{name}.py"
    file_path.write_text(code, encoding="utf-8")
    spec = importlib.util.spec_from_file_location(name, file_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_single_file_app_extracts_client_and_blocks_server_secrets(tmp_path: Path) -> None:
    mod_name = "g3_single_file_sample_ok"
    code = '''
import sqlite3
import pyfront as pf

SERVER_API_SECRET = "sk-live-do-not-ship"

app = pf.App(title="Single File Demo")

@app.server
async def fetch_secret(session):
    assert sqlite3.sqlite_version
    return {"secret_len": len(SERVER_API_SECRET)}

@pf.client
def fmt_badge(n: int) -> str:
    return f"Count={n}"

@app.page("/")
def home():
    count = pf.state(0)
    return pf.Column(
        pf.Heading("Single File"),
        pf.Text(lambda: fmt_badge(count.value)),
        pf.Button("Inc", on_click=lambda: count.set(count.value + 1)),
    )
'''
    try:
        mod = _write_temp_module(tmp_path, mod_name, code)
        client = TestClient(mod.app.asgi_app)
        bundle_resp = client.get("/_pyfront/client/bundle.json")
        assert bundle_resp.status_code == 200
        bundle = bundle_resp.json()
        user_files = bundle["user_files"]
        combined_user_src = "\n".join(user_files.values())
        assert "def fmt_badge" in combined_user_src
        assert "def home" in combined_user_src
        assert "sk-live-do-not-ship" not in combined_user_src
        assert "SERVER_API_SECRET" not in combined_user_src
        assert "sqlite3" not in combined_user_src
        assert "fetch_secret" not in combined_user_src

        boot = client.get("/_pyfront/bootstrap").json()
        assert boot["debug"] is False
    finally:
        sys.modules.pop(mod_name, None)


def test_single_file_app_rejects_direct_server_call_and_secret_leak(tmp_path: Path) -> None:
    mod_name = "g3_single_file_bad_call"
    code = '''
import pyfront as pf

app = pf.App()

@app.server
def load_users():
    return ["alice"]

@app.page("/")
def home():
    data = load_users()
    return pf.Text(str(data))
'''
    try:
        mod = _write_temp_module(tmp_path, mod_name, code)
        with pytest.raises(Exception, match="cannot reference server handler 'load_users'"):
            _ = mod.app.asgi_app
    finally:
        sys.modules.pop(mod_name, None)


def _disable_pyodide_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    def _no_runtime(*_args: object, **_kwargs: object) -> None:
        return None

    monkeypatch.setattr(runtime_assets, "resolve_pyodide_dir", _no_runtime)
    monkeypatch.setattr(deps_resolver, "resolve_pyodide_dir", _no_runtime)
    monkeypatch.setattr(sys.modules["pyfront.cli.main"], "resolve_pyodide_dir", _no_runtime)


@pytest.mark.parametrize("template_name", TEMPLATE_NAMES)
def test_cli_create_all_templates_and_check(
    tmp_path: Path, template_name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _disable_pyodide_runtime(monkeypatch)
    proj = tmp_path / f"demo_{template_name}"
    rc = main(["create", str(proj), "--template", template_name])
    assert rc == 0
    for expected in (
        "pyproject.toml",
        "pyfront.toml",
        "app.py",
        "client/main.py",
        "README.md",
        ".gitignore",
    ):
        assert (proj / expected).is_file()
    assert (proj / "assets").is_dir()

    monkeypatch.chdir(proj)
    monkeypatch.delitem(sys.modules, "app", raising=False)
    importlib.invalidate_caches()
    assert main(["check", "app:app"]) == 0


def test_cli_check_dependency_free_vs_declared_and_lockfile_without_pyodide(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _disable_pyodide_runtime(monkeypatch)
    proj = tmp_path / "dep_free_app"
    assert main(["create", str(proj), "--template", "minimal"]) == 0
    monkeypatch.chdir(proj)

    def _run_check() -> tuple[int, str, str]:
        monkeypatch.delitem(sys.modules, "app", raising=False)
        importlib.invalidate_caches()
        capsys.readouterr()
        rc = main(["check", "app:app"])
        captured = capsys.readouterr()
        return rc, captured.out, captured.err

    client_main = proj / "client" / "main.py"
    orig_client = client_main.read_text(encoding="utf-8")

    # Case A: stdlib imports remain allowed when no lockfile and dependencies = []
    client_main.write_text(f"import json\nimport math\n{orig_client}", encoding="utf-8")
    rc_a, _, err_a = _run_check()
    assert rc_a == 0, err_a

    # Case B: undeclared third-party imports remain rejected when dependencies = []
    client_main.write_text(f"import fake_third_party_pkg\n{orig_client}", encoding="utf-8")
    rc_b, _, err_b = _run_check()
    assert rc_b == 1
    assert "Undeclared third-party package 'fake_third_party_pkg'" in err_b

    # Case C: malformed/invalid pyfront.toml still fails dependency config check
    toml_path = proj / "pyfront.toml"
    orig_toml = toml_path.read_text(encoding="utf-8")
    toml_path.write_text('[runtime]\nengine = "react"\n', encoding="utf-8")
    client_main.write_text(orig_client, encoding="utf-8")
    rc_c, _, err_c = _run_check()
    assert rc_c == 1
    assert "Dependency check FAILED" in err_c

    # Case D: non-empty [client].dependencies without lockfile still requires Pyodide assets
    toml_path.write_text(
        '[app]\nname = "dep_free_app"\n\n[client]\ndependencies = ["pydantic>=2.0"]\n',
        encoding="utf-8",
    )
    rc_d, _, err_d = _run_check()
    assert rc_d == 1
    assert f"Pyodide {PYODIDE_VERSION} assets are required" in err_d

    # Case E: existing valid pyfront.lock.json is loaded and enforced without Pyodide assets
    toml_path.write_text(
        orig_toml.replace("dependencies = []", 'dependencies = ["tinyfmt>=1.0"]'),
        encoding="utf-8",
    )
    lock = PyFrontLock(
        lock_version=1,
        engine="pyodide",
        pyodide_version=PYODIDE_VERSION,
        python_version="3.14",
        abi_version="cp314",
        platform="emscripten_wasm32",
        direct_dependencies=("tinyfmt>=1.0",),
        preload=(),
        packages={
            "tinyfmt": LockedPackage(
                name="tinyfmt",
                version="1.2.0",
                file_name="tinyfmt-1.2.0-py3-none-any.whl",
                sha256="a" * 64,
                depends=(),
                imports=("tinyfmt",),
                source="wheelhouse",
            )
        },
    )
    write_lockfile(lock, proj / "pyfront.lock.json")

    client_main.write_text(f"import tinyfmt\n{orig_client}", encoding="utf-8")
    rc_e1, _, err_e1 = _run_check()
    assert rc_e1 == 0, err_e1

    client_main.write_text(f"import other_undeclared_pkg\n{orig_client}", encoding="utf-8")
    rc_e2, _, err_e2 = _run_check()
    assert rc_e2 == 1
    assert "Undeclared third-party package 'other_undeclared_pkg'" in err_e2


@pytest.mark.runtime_assets
def test_cli_doctor_reports_real_ok_and_missing_cache_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pyodide_dir = resolve_pyodide_dir()
    if pyodide_dir is None:
        pytest.skip("Local Pyodide runtime assets not installed.")

    # Missing dependency cache case -> ERROR with actionable hint
    toml_path = tmp_path / "pyfront.toml"
    toml_path.write_text(
        '[app]\nname = "doc-test"\n\n[client]\ndependencies = ["packaging"]\n',
        encoding="utf-8",
    )
    rc_err = main(
        [
            "doctor",
            "--config",
            str(toml_path),
            "--pyodide-dir",
            str(pyodide_dir),
            "--json",
        ]
    )
    assert rc_err == 1
    out_err = json.loads(capsys.readouterr().out)
    assert out_err["ok"] is False
    assert any(c["status"] == "ERROR" for c in out_err["checks"])

    # Clean project case -> OK
    rc_ok_create = main(["create", str(tmp_path / "healthy"), "--template", "minimal"])
    assert rc_ok_create == 0
    rc_ok = main(
        [
            "doctor",
            "--config",
            str(tmp_path / "healthy" / "pyfront.toml"),
            "--pyodide-dir",
            str(pyodide_dir),
            "--json",
        ]
    )
    assert rc_ok == 0
    capsys.readouterr()


def test_structured_error_payload_debug_vs_production() -> None:
    def _boom() -> None:
        raise ValueError("bad input value")

    debug_ops: list[dict[str, Any]] = []
    r_debug = RuntimeRenderer(emit_batch=debug_ops.extend, debug=True)
    r_debug.mount(pf.Button("Crash", on_click=_boom))
    hid = next(iter(r_debug._handlers))
    r_debug.dispatch_event(hid, {"name": "click", "target_id": "pf-0"})
    err_dbg = next(op for op in debug_ops if op.get("op") == "runtime_error")
    assert err_dbg["exc_type"] == "ValueError"
    assert "bad input value" in err_dbg["message"]
    assert err_dbg["event_name"] == "click"
    assert "traceback" in err_dbg and "ValueError: bad input value" in err_dbg["traceback"]

    prod_ops: list[dict[str, Any]] = []
    r_prod = RuntimeRenderer(emit_batch=prod_ops.extend, debug=False)
    r_prod.mount(pf.Button("Crash", on_click=_boom))
    hid_p = next(iter(r_prod._handlers))
    r_prod.dispatch_event(hid_p, {"name": "click", "target_id": "pf-0"})
    err_prod = next(op for op in prod_ops if op.get("op") == "runtime_error")
    assert "traceback" not in err_prod
    assert "filename" not in err_prod
    assert err_prod["message"] == "An application error occurred."


def test_authenticated_upload_and_streaming_ws_rpc_with_server_push(tmp_path: Path) -> None:
    import asyncio

    app = pf.App(title="Stream & Upload Test", max_upload_bytes=128)
    received_uploads: list[tuple[str, bytes]] = []

    @app.upload
    async def save_upload(filename: str, content: bytes, session: Any) -> dict[str, Any]:
        received_uploads.append((filename, content))
        return {"stored_bytes": len(content), "session": session.session_id}

    @app.server
    async def stream_items(count: int, session: Any):
        await session.emit("progress", {"phase": "started"})
        for i in range(count):
            await asyncio.sleep(0.01)
            yield {"index": i}
        await session.emit("progress", {"phase": "finished"})

    @app.page("/")
    def home():
        return pf.Text("Ready")

    client = TestClient(app.asgi_app)
    boot = client.get("/_pyfront/bootstrap").json()
    sid = boot["session_id"]
    tok = boot["session_token"]

    # Unauthorized upload rejected
    r_unauth = client.post("/_pyfront/upload", content=b"abc")
    assert r_unauth.status_code == 401

    # Oversized upload rejected cleanly
    r_big = client.post(
        "/_pyfront/upload",
        content=b"x" * 256,
        headers={
            "X-PyFront-Session-Id": sid,
            "X-PyFront-Session-Token": tok,
            "X-PyFront-Filename": "big.bin",
        },
    )
    assert r_big.status_code == 413

    # Valid upload invokes @app.upload and returns SHA-256
    r_ok = client.post(
        "/_pyfront/upload",
        content=b"hello-pyfront",
        headers={
            "X-PyFront-Session-Id": sid,
            "X-PyFront-Session-Token": tok,
            "X-PyFront-Filename": "hello.txt",
            "X-PyFront-Content-Type": "text/plain",
        },
    )
    assert r_ok.status_code == 200
    up_json = r_ok.json()
    assert up_json["ok"] is True
    assert up_json["file"]["size"] == len(b"hello-pyfront")
    assert received_uploads == [("hello.txt", b"hello-pyfront")]

    # WebSocket streaming + server push + mid-stream cancellation
    with client.websocket_connect(f"/_pyfront/rpc?session_id={sid}&token={tok}") as ws:
        ws.send_json(
            {"v": 2, "type": "rpc", "call_id": "s1", "fn": "stream_items", "args": [3]}
        )
        frames = [ws.receive_json() for _ in range(6)]
        events = [f for f in frames if f["type"] == "server_event"]
        chunks = [f for f in frames if f["type"] == "rpc_stream"]
        ends = [f for f in frames if f["type"] == "rpc_stream_end"]
        assert [e["payload"]["phase"] for e in events] == ["started", "finished"]
        assert [c["chunk"]["index"] for c in chunks] == [0, 1, 2]
        assert ends[0]["cancelled"] is False

        # Cancel mid-stream
        ws.send_json(
            {"v": 2, "type": "rpc", "call_id": "s2", "fn": "stream_items", "args": [50]}
        )
        first = ws.receive_json()
        assert first["type"] in ("server_event", "rpc_stream")
        ws.send_json({"v": 2, "type": "rpc_cancel", "call_id": "s2"})
        saw_cancel = False
        for _ in range(10):
            msg = ws.receive_json()
            if msg["type"] == "rpc_stream_end":
                saw_cancel = msg["cancelled"] is True
                break
        assert saw_cancel


def test_pyodide_version_constant() -> None:
    assert PYODIDE_VERSION == "314.0.8"


@pytest.mark.runtime_assets
def test_offline_lock_resolution_for_ecosystem_packages(tmp_path: Path) -> None:
    from pyfront.deps.config import load_pyfront_toml
    from pyfront.deps.resolver import resolve_client_dependencies

    pyodide_dir = resolve_pyodide_dir()
    if pyodide_dir is None:
        pytest.skip("Local Pyodide runtime assets missing.")

    toml_path = tmp_path / "pyfront.toml"
    toml_path.write_text(
        '[app]\nname = "eco"\n\n[client]\ndependencies = ["packaging", "pydantic", "numpy"]\n',
        encoding="utf-8",
    )
    cfg = load_pyfront_toml(toml_path)
    lock = resolve_client_dependencies(cfg, pyodide_dir=pyodide_dir)
    names = {pkg.name for pkg in lock.packages.values()}
    assert {"packaging", "pydantic", "numpy"}.issubset(names)
    assert "pydantic-core" in names or "pydantic_core" in names
    assert all(len(pkg.sha256) == 64 for pkg in lock.packages.values())
