"""Integration & security tests for Pyodide ASGI backend, asset serving, and RPC v2."""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import pyfront as pf
from pyfront.browser_runtime.boundary import ExecutionBoundaryError


def _make_pyodide_app(tmp_path: Path, *, debug: bool = False) -> pf.App:
    client_py = tmp_path / "client.py"
    client_py.write_text(
        """
import pyfront as pf

def home():
    return pf.Page(pf.Heading("Test"))
""",
        encoding="utf-8",
    )
    app = pf.App(
        title="Pyodide Test App",
        runtime="pyodide",
        client_file=client_py,
        debug=debug,
        max_ws_bytes=512,
    )

    @app.server("add")
    async def add(a: int, b: int, session: pf.Session) -> dict[str, int]:
        calls = int(session.data.get("calls", 0)) + 1
        session.data["calls"] = calls
        return {"sum": a + b, "calls": calls}

    @app.server("sync_slow")
    def sync_slow() -> dict[str, int]:
        time.sleep(0.02)
        return {"tid": threading.get_ident()}

    @app.server("boom")
    async def boom() -> None:
        raise RuntimeError("sensitive_db_password_leak")

    return app


def test_app_startup_rejects_boundary_violation(tmp_path: Path) -> None:
    bad_client = tmp_path / "client.py"
    bad_client.write_text("import sqlite3\ndef home(): pass\n", encoding="utf-8")
    app = pf.App(runtime="pyodide", client_file=bad_client)
    with pytest.raises(ExecutionBoundaryError, match="sqlite3"):
        _ = app.asgi_app


@pytest.mark.runtime_assets
def test_pyodide_bootstrap_bundle_and_mime_headers(tmp_path: Path) -> None:
    app = _make_pyodide_app(tmp_path)
    client = TestClient(app.asgi_app)

    r_html = client.get("/")
    assert r_html.status_code == 200
    assert "'wasm-unsafe-eval'" in r_html.headers["content-security-policy"]
    assert "pf-shell-loader" in r_html.text
    assert 'name="pf-background-start" content="true"' in r_html.text
    assert 'name="pf-service-worker" content="true"' in r_html.text

    r_js = client.get("/_pyfront/bridge/main.js")
    assert r_js.status_code == 200
    assert "javascript" in r_js.headers["content-type"]
    assert "ensureReady" in r_js.text
    assert "workerStartCount" in r_js.text

    r_sw = client.get("/sw.js")
    assert r_sw.status_code == 200
    assert "javascript" in r_sw.headers["content-type"]
    assert r_sw.headers["service-worker-allowed"] == "/"

    r_bundle = client.get("/_pyfront/client/bundle.json")
    assert r_bundle.status_code == 200
    bundle = r_bundle.json()
    assert "user_client.py" in bundle["files"]
    assert "pyfront/__init__.py" in bundle["files"]

    r_mjs = client.get("/_pyfront/pyodide/314.0.8/pyodide.mjs")
    assert r_mjs.status_code == 200
    assert "javascript" in r_mjs.headers["content-type"]

    r_wasm = client.get("/_pyfront/pyodide/314.0.8/pyodide.asm.wasm")
    assert r_wasm.status_code == 200
    assert r_wasm.headers["content-type"] == "application/wasm"

    # Path traversal blocked (both normalized /_pyfront/* and encoded %2e%2e)
    assert client.get("/_pyfront/pyodide/314.0.8/../../package.json").status_code == 404
    assert client.get("/_pyfront/pyodide/314.0.8/%2e%2e/package.json").status_code == 404
    assert client.get("/_pyfront/bridge/../server.py").status_code == 404


@pytest.mark.parametrize("background_start", [False, True])
@pytest.mark.parametrize("service_worker", [False, True])
def test_app_runtime_flags_are_rendered_consistently(
    tmp_path: Path, background_start: bool, service_worker: bool
) -> None:
    client_py = tmp_path / "client.py"
    client_py.write_text(
        "import pyfront as pf\ndef home(): return pf.Text('ok')\n", encoding="utf-8"
    )
    app = pf.App(
        client_file=client_py,
        background_start=background_start,
        service_worker=service_worker,
    )
    response = TestClient(app.asgi_app).get("/")
    assert response.status_code == 200
    assert (
        f'name="pf-background-start" content="{str(background_start).lower()}"'
        in response.text
    )
    assert (
        f'name="pf-service-worker" content="{str(service_worker).lower()}"'
        in response.text
    )
    assert TestClient(app.asgi_app).get("/sw.js").status_code == 200


@pytest.mark.parametrize("background_start", [False, True])
@pytest.mark.parametrize("service_worker", [False, True])
def test_toml_runtime_flags_are_rendered_consistently(
    tmp_path: Path, background_start: bool, service_worker: bool
) -> None:
    client_py = tmp_path / "client.py"
    client_py.write_text(
        "import pyfront as pf\ndef home(): return pf.Text('ok')\n", encoding="utf-8"
    )
    config_path = tmp_path / "pyfront.toml"
    config_path.write_text(
        "[runtime]\n"
        f"background_start = {str(background_start).lower()}\n"
        f"service_worker = {str(service_worker).lower()}\n",
        encoding="utf-8",
    )
    app = pf.App(client_file=client_py, pyfront_toml=config_path)
    response = TestClient(app.asgi_app).get("/")
    assert response.status_code == 200
    assert (
        f'name="pf-background-start" content="{str(background_start).lower()}"'
        in response.text
    )
    assert (
        f'name="pf-service-worker" content="{str(service_worker).lower()}"'
        in response.text
    )


def test_rpc_ws_security_isolation_and_error_sanitization(tmp_path: Path) -> None:
    app = _make_pyodide_app(tmp_path, debug=False)
    client = TestClient(app.asgi_app)

    b1 = client.get("/_pyfront/bootstrap?path=/").json()
    b2 = client.get("/_pyfront/bootstrap?path=/").json()

    # Cross-origin rejected
    with pytest.raises(WebSocketDisconnect) as ws_exc, client.websocket_connect(
        f"/_pyfront/rpc?session_id={b1['session_id']}&token={b1['session_token']}",
        headers={"Origin": "https://evil.example"},
    ):
        pass
    assert ws_exc.value.code == 1008

    main_tid = threading.get_ident()
    with (
        client.websocket_connect(
            f"/_pyfront/rpc?session_id={b1['session_id']}&token={b1['session_token']}"
        ) as ws1,
        client.websocket_connect(
            f"/_pyfront/rpc?session_id={b2['session_id']}&token={b2['session_token']}"
        ) as ws2,
    ):
        # Session 1 async RPC
        ws1.send_json({"v": 2, "type": "rpc", "call_id": "c1", "fn": "add", "args": [2, 5]})
        r1 = ws1.receive_json()
        assert r1["type"] == "rpc_result"
        assert r1["value"] == {"sum": 7, "calls": 1}

        # Session 2 remains isolated (calls=1, not 2)
        ws2.send_json({"v": 2, "type": "rpc", "call_id": "c2", "fn": "add", "args": [1, 1]})
        r2 = ws2.receive_json()
        assert r2["value"] == {"sum": 2, "calls": 1}

        # Sync handler offloaded to worker thread
        ws1.send_json({"v": 2, "type": "rpc", "call_id": "c3", "fn": "sync_slow"})
        r3 = ws1.receive_json()
        assert r3["value"]["tid"] != main_tid

        # Unhandled error sanitized when debug=False
        ws1.send_json({"v": 2, "type": "rpc", "call_id": "c4", "fn": "boom"})
        r4 = ws1.receive_json()
        assert r4["type"] == "rpc_error"
        assert r4["code"] == "HANDLER_ERROR"
        assert "sensitive_db_password_leak" not in r4["message"]

        # Unknown RPC handler rejected
        ws1.send_json({"v": 2, "type": "rpc", "call_id": "c5", "fn": "nonexistent"})
        r5 = ws1.receive_json()
        assert r5["code"] == "HANDLER_NOT_FOUND"
