"""Versioned JSON RPC protocol (v: 2) between browser Pyodide and CPython ASGI."""

from __future__ import annotations

from typing import Any

from pyfront.protocol.messages import ErrorCode, ProtocolValidationError

RPC_PROTOCOL_VERSION = 2


def rpc_result_envelope(*, call_id: str, value: Any) -> dict[str, Any]:
    return {
        "v": RPC_PROTOCOL_VERSION,
        "type": "rpc_result",
        "call_id": call_id,
        "value": value,
    }


def rpc_error_envelope(
    *,
    code: ErrorCode,
    message: str,
    call_id: str | None = None,
    recoverable: bool = True,
) -> dict[str, Any]:
    msg: dict[str, Any] = {
        "v": RPC_PROTOCOL_VERSION,
        "type": "rpc_error",
        "code": code.value,
        "message": message,
        "recoverable": recoverable,
    }
    if call_id is not None:
        msg["call_id"] = call_id
    return msg


def rpc_pong_envelope(ts: int | float | None = None) -> dict[str, Any]:
    msg: dict[str, Any] = {"v": RPC_PROTOCOL_VERSION, "type": "pong"}
    if ts is not None:
        msg["ts"] = ts
    return msg


def rpc_stream_chunk_envelope(*, call_id: str, seq: int, chunk: Any) -> dict[str, Any]:
    return {
        "v": RPC_PROTOCOL_VERSION,
        "type": "rpc_stream",
        "call_id": call_id,
        "seq": seq,
        "chunk": chunk,
    }


def rpc_stream_end_envelope(*, call_id: str, cancelled: bool = False) -> dict[str, Any]:
    return {
        "v": RPC_PROTOCOL_VERSION,
        "type": "rpc_stream_end",
        "call_id": call_id,
        "cancelled": cancelled,
    }


def server_event_envelope(*, event: str, seq: int, payload: Any = None) -> dict[str, Any]:
    return {
        "v": RPC_PROTOCOL_VERSION,
        "type": "server_event",
        "event": event,
        "seq": seq,
        "payload": payload,
    }


def validate_rpc_client_envelope(data: Any) -> dict[str, Any]:
    """Validate incoming WebSocket JSON RPC messages from the browser Python worker."""
    if not isinstance(data, dict):
        raise ProtocolValidationError(
            ErrorCode.INVALID_ENVELOPE, "RPC envelope must be a JSON object."
        )

    raw_call_id = data.get("call_id")
    call_id = raw_call_id if isinstance(raw_call_id, str) else None

    version = data.get("v")
    if version != RPC_PROTOCOL_VERSION:
        raise ProtocolValidationError(
            ErrorCode.UNSUPPORTED_VERSION,
            f"Unsupported RPC protocol version: {version!r}. Expected {RPC_PROTOCOL_VERSION}.",
            request_id=call_id,
        )

    msg_type = data.get("type")
    if msg_type == "ping":
        ts = data.get("ts")
        if ts is not None and not isinstance(ts, (int, float)):
            raise ProtocolValidationError(
                ErrorCode.INVALID_ENVELOPE,
                "'ping.ts' must be numeric.",
                request_id=call_id,
            )
        return data

    if msg_type == "rpc_cancel":
        if not call_id:
            raise ProtocolValidationError(
                ErrorCode.INVALID_ENVELOPE,
                "'rpc_cancel.call_id' must be a non-empty string.",
            )
        return data

    if msg_type == "rpc":
        if not call_id:
            raise ProtocolValidationError(
                ErrorCode.INVALID_ENVELOPE, "'rpc.call_id' must be a non-empty string."
            )
        fn = data.get("fn")
        if not isinstance(fn, str) or not fn:
            raise ProtocolValidationError(
                ErrorCode.INVALID_ENVELOPE,
                "'rpc.fn' must be a non-empty string.",
                request_id=call_id,
            )
        args = data.get("args", [])
        if not isinstance(args, list):
            raise ProtocolValidationError(
                ErrorCode.INVALID_ENVELOPE,
                "'rpc.args' must be a JSON array.",
                request_id=call_id,
            )
        kwargs = data.get("kwargs", {})
        if not isinstance(kwargs, dict):
            raise ProtocolValidationError(
                ErrorCode.INVALID_ENVELOPE,
                "'rpc.kwargs' must be a JSON object.",
                request_id=call_id,
            )
        return data

    raise ProtocolValidationError(
        ErrorCode.INVALID_ENVELOPE,
        f"Unknown RPC message type: {msg_type!r}.",
        request_id=call_id,
    )
