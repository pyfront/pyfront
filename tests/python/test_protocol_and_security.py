"""Protocol validation and security guardrail tests."""

from __future__ import annotations

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import pyfront.legacy as pf
from pyfront.protocol.messages import (
    ErrorCode,
    ProtocolValidationError,
    validate_client_envelope,
)


def _make_app() -> pf.App:
    app = pf.App(title="Security Test App", max_ws_bytes=256, runtime="legacy")

    @app.page("/")
    def home() -> pf.Element:
        msg = pf.signal("<script>alert(1)</script>", name="msg")

        def valid_cb(ctx: pf.EventContext) -> None:
            ctx.set_signal(msg, "updated")

        return pf.Page(
            pf.Text(msg),
            pf.Button("Run", on_click=pf.server_action(valid_cb, read=[msg])),
        )

    return app


def test_validate_client_envelope_rejects_bad_version_and_shape() -> None:
    with pytest.raises(ProtocolValidationError) as exc:
        validate_client_envelope({"v": 99, "type": "ping"})
    assert exc.value.code == ErrorCode.UNSUPPORTED_VERSION

    with pytest.raises(ProtocolValidationError) as exc2:
        validate_client_envelope({"v": 1, "type": "event", "handler_id": ""})
    assert exc2.value.code == ErrorCode.INVALID_ENVELOPE


def test_ws_rejects_disallowed_origin_and_invalid_token() -> None:
    app = _make_app()
    client = TestClient(app.asgi_app)
    boot = client.get("/_pyfront/bootstrap?path=/").json()

    # Cross-origin WebSocket handshake must be rejected with 1008.
    with pytest.raises(WebSocketDisconnect) as ws_exc, client.websocket_connect(
        f"/_pyfront/ws?session_id={boot['session_id']}&token={boot['session_token']}",
        headers={"Origin": "https://evil.example"},
    ):
        pass
    assert ws_exc.value.code == 1008

    # Wrong token must receive UNAUTHORIZED and close.
    with client.websocket_connect(
        f"/_pyfront/ws?session_id={boot['session_id']}&token=wrong-token",
    ) as ws:
        err = ws.receive_json()
        assert err["type"] == "error"
        assert err["code"] == "UNAUTHORIZED"


def test_ws_rejects_unknown_handler_and_oversized_frame() -> None:
    app = _make_app()
    client = TestClient(app.asgi_app)
    boot = client.get("/_pyfront/bootstrap?path=/").json()

    with client.websocket_connect(
        f"/_pyfront/ws?session_id={boot['session_id']}&token={boot['session_token']}",
    ) as ws:
        # Forged / non-existent handler ID must be rejected.
        ws.send_json(
            {
                "v": 1,
                "type": "event",
                "request_id": "r1",
                "handler_id": "h_forged_not_in_session",
                "event": {"name": "click", "target_id": "pf-0"},
                "signals": {},
            }
        )
        err = ws.receive_json()
        assert err["code"] == "HANDLER_NOT_FOUND"
        assert err["request_id"] == "r1"

        # Frame exceeding max_ws_bytes (256) must return PAYLOAD_TOO_LARGE.
        ws.send_text("x" * 512)
        err2 = ws.receive_json()
        assert err2["code"] == "PAYLOAD_TOO_LARGE"


def test_static_asset_path_traversal_returns_404_and_security_headers_present() -> None:
    app = _make_app()
    client = TestClient(app.asgi_app)

    r_trav = client.get("/_pyfront/assets/../../core/app.py")
    assert r_trav.status_code == 404

    r_home = client.get("/")
    assert r_home.status_code == 200
    assert r_home.headers["x-content-type-options"] == "nosniff"
    assert "'unsafe-eval'" not in r_home.headers["content-security-policy"]
