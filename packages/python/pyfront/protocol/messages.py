"""Versioned JSON wire protocol (v: 1) schemas and validation."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any

PROTOCOL_VERSION = 1


class ErrorCode(StrEnum):
    """Standard protocol error codes."""

    INVALID_ENVELOPE = "INVALID_ENVELOPE"
    UNSUPPORTED_VERSION = "UNSUPPORTED_VERSION"
    UNAUTHORIZED = "UNAUTHORIZED"
    SESSION_EXPIRED = "SESSION_EXPIRED"
    HANDLER_NOT_FOUND = "HANDLER_NOT_FOUND"
    VALIDATION_ERROR = "VALIDATION_ERROR"
    HANDLER_ERROR = "HANDLER_ERROR"
    PAYLOAD_TOO_LARGE = "PAYLOAD_TOO_LARGE"


PatchOp = dict[str, Any]


@dataclass(slots=True)
class ProtocolValidationError(Exception):
    """Raised when an incoming client message violates protocol v1."""

    code: ErrorCode
    message: str
    request_id: str | None = None


def set_signal_op(signal_id: str, value: Any) -> PatchOp:
    return {"op": "set_signal", "id": signal_id, "value": value}


def set_prop_op(node_id: str, prop: str, value: Any) -> PatchOp:
    return {"op": "set_prop", "node_id": node_id, "prop": prop, "value": value}


def set_text_op(node_id: str, value: str) -> PatchOp:
    return {"op": "set_text", "node_id": node_id, "value": value}


def replace_node_op(node_id: str, node: dict[str, Any]) -> PatchOp:
    return {"op": "replace_node", "node_id": node_id, "node": node}


def insert_child_op(parent_id: str, index: int, node: dict[str, Any]) -> PatchOp:
    return {"op": "insert_child", "parent_id": parent_id, "index": index, "node": node}


def remove_child_op(node_id: str) -> PatchOp:
    return {"op": "remove_child", "node_id": node_id}


def bootstrap_envelope(
    *,
    session_id: str,
    session_token: str,
    path: str,
    title: str,
    theme: str,
    theme_tokens: dict[str, str],
    signals: dict[str, Any],
    tree: dict[str, Any],
) -> dict[str, Any]:
    """Build the initial HTTP bootstrap response payload."""
    return {
        "v": PROTOCOL_VERSION,
        "session_id": session_id,
        "session_token": session_token,
        "path": path,
        "title": title,
        "theme": theme,
        "theme_tokens": theme_tokens,
        "signals": signals,
        "tree": tree,
    }


def patch_envelope(ops: list[PatchOp], *, request_id: str | None = None) -> dict[str, Any]:
    """Build a targeted server->client patch message."""
    msg: dict[str, Any] = {"v": PROTOCOL_VERSION, "type": "patch", "ops": ops}
    if request_id is not None:
        msg["request_id"] = request_id
    return msg


def error_envelope(
    *,
    code: ErrorCode,
    message: str,
    request_id: str | None = None,
    recoverable: bool = True,
) -> dict[str, Any]:
    """Build a structured server->client error message."""
    msg: dict[str, Any] = {
        "v": PROTOCOL_VERSION,
        "type": "error",
        "code": code.value,
        "message": message,
        "recoverable": recoverable,
    }
    if request_id is not None:
        msg["request_id"] = request_id
    return msg


def pong_envelope(ts: int | float | None = None) -> dict[str, Any]:
    """Build a heartbeat pong response."""
    msg: dict[str, Any] = {"v": PROTOCOL_VERSION, "type": "pong"}
    if ts is not None:
        msg["ts"] = ts
    return msg


def validate_client_envelope(data: Any) -> dict[str, Any]:
    """Validate an incoming client WebSocket JSON envelope against v1 schema."""
    if not isinstance(data, dict):
        raise ProtocolValidationError(
            ErrorCode.INVALID_ENVELOPE, "Envelope must be a JSON object."
        )

    raw_req_id = data.get("request_id")
    request_id = raw_req_id if isinstance(raw_req_id, str) else None

    version = data.get("v")
    if version != PROTOCOL_VERSION:
        raise ProtocolValidationError(
            ErrorCode.UNSUPPORTED_VERSION,
            f"Unsupported protocol version: {version!r}. Expected {PROTOCOL_VERSION}.",
            request_id=request_id,
        )

    msg_type = data.get("type")
    if msg_type == "ping":
        ts = data.get("ts")
        if ts is not None and not isinstance(ts, (int, float)):
            raise ProtocolValidationError(
                ErrorCode.INVALID_ENVELOPE,
                "'ping.ts' must be numeric when provided.",
                request_id=request_id,
            )
        return data

    if msg_type == "event":
        handler_id = data.get("handler_id")
        if not isinstance(handler_id, str) or not handler_id:
            raise ProtocolValidationError(
                ErrorCode.INVALID_ENVELOPE,
                "'event.handler_id' must be a non-empty string.",
                request_id=request_id,
            )
        event_obj = data.get("event", {})
        if not isinstance(event_obj, dict):
            raise ProtocolValidationError(
                ErrorCode.INVALID_ENVELOPE,
                "'event.event' must be an object.",
                request_id=request_id,
            )
        signals_obj = data.get("signals", {})
        if not isinstance(signals_obj, dict):
            raise ProtocolValidationError(
                ErrorCode.INVALID_ENVELOPE,
                "'event.signals' must be an object.",
                request_id=request_id,
            )
        return data

    raise ProtocolValidationError(
        ErrorCode.INVALID_ENVELOPE,
        f"Unknown or unsupported client message type: {msg_type!r}.",
        request_id=request_id,
    )
