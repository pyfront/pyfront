"""Per-session state isolation, SessionStore protocol, and EventContext."""

from __future__ import annotations

import hmac
import secrets
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

from pyfront.protocol.messages import (
    PatchOp,
    patch_envelope,
    replace_node_op,
    set_prop_op,
    set_signal_op,
    set_text_op,
)
from pyfront.reactive.signals import ServerAction, Signal


@dataclass(frozen=True, slots=True)
class EventPayload:
    """Metadata for a UI event dispatched from the browser."""

    name: str
    target_id: str
    value: Any = None


@dataclass
class Session:
    """Isolated per-tab/per-connection server session."""

    session_id: str
    session_token: str
    path: str
    created_at: float
    last_seen: float
    data: dict[str, Any] = field(default_factory=dict)
    handlers: dict[str, ServerAction] = field(default_factory=dict)
    signals: dict[str, Any] = field(default_factory=dict)
    _emit_fn: Callable[[str, Any], Awaitable[bool]] | None = field(
        default=None, repr=False, compare=False
    )

    def verify_token(self, token: str | None) -> bool:
        if not token or not isinstance(token, str):
            return False
        return hmac.compare_digest(self.session_token, token)

    async def emit(self, event: str, payload: Any = None) -> bool:
        """Push an ordered event frame to the session's active browser WebSocket."""
        if self._emit_fn is None:
            return False
        return await self._emit_fn(event, payload)


class SessionStore(Protocol):
    """Protocol enabling future external session stores (e.g., Redis)."""

    def create(
        self,
        *,
        path: str,
        handlers: dict[str, ServerAction],
        signals: dict[str, Any],
    ) -> Session: ...

    def get(self, session_id: str) -> Session | None: ...

    def touch(self, session_id: str) -> None: ...

    def delete(self, session_id: str) -> None: ...

    def prune_expired(self) -> int: ...


class InMemorySessionStore:
    """Thread/async-safe single-process in-memory session store with TTL eviction."""

    def __init__(self, *, ttl_seconds: float = 1800.0, max_sessions: int = 10_000) -> None:
        self.ttl_seconds = ttl_seconds
        self.max_sessions = max_sessions
        self._sessions: dict[str, Session] = {}

    def create(
        self,
        *,
        path: str,
        handlers: dict[str, ServerAction],
        signals: dict[str, Any],
    ) -> Session:
        self.prune_expired()
        if len(self._sessions) >= self.max_sessions:
            # Evict oldest session to bound memory growth cleanly.
            oldest_id = min(self._sessions, key=lambda sid: self._sessions[sid].last_seen)
            self._sessions.pop(oldest_id, None)

        now = time.monotonic()
        session = Session(
            session_id=str(uuid.uuid4()),
            session_token=secrets.token_urlsafe(32),
            path=path,
            created_at=now,
            last_seen=now,
            handlers=dict(handlers),
            signals=dict(signals),
        )
        self._sessions[session.session_id] = session
        return session

    def get(self, session_id: str) -> Session | None:
        session = self._sessions.get(session_id)
        if session is None:
            return None
        if (time.monotonic() - session.last_seen) > self.ttl_seconds:
            self._sessions.pop(session_id, None)
            return None
        return session

    def touch(self, session_id: str) -> None:
        session = self._sessions.get(session_id)
        if session is not None:
            session.last_seen = time.monotonic()

    def delete(self, session_id: str) -> None:
        self._sessions.pop(session_id, None)

    def prune_expired(self) -> int:
        now = time.monotonic()
        expired = [
            sid
            for sid, sess in self._sessions.items()
            if (now - sess.last_seen) > self.ttl_seconds
        ]
        for sid in expired:
            self._sessions.pop(sid, None)
        return len(expired)


class EventContext:
    """Execution context passed to Python server callbacks."""

    def __init__(
        self,
        *,
        session: Session,
        signals: dict[str, Any],
        event: EventPayload,
        request_id: str | None,
        sender: Callable[[dict[str, Any]], Awaitable[None]],
    ) -> None:
        self.session = session
        self.session_id = session.session_id
        self.signals = signals
        self.event = event
        self._request_id = request_id
        self._sender = sender
        self._pending_ops: list[PatchOp] = []

    def signal_value(self, sig: Signal[Any] | str, default: Any = None) -> Any:
        sig_id = sig.id if isinstance(sig, Signal) else sig
        return self.signals.get(sig_id, self.session.signals.get(sig_id, default))

    def set_signal(self, sig: Signal[Any] | str, value: Any) -> None:
        sig_id = sig.id if isinstance(sig, Signal) else sig
        self.session.signals[sig_id] = value
        self.signals[sig_id] = value
        self._pending_ops.append(set_signal_op(sig_id, value))

    def set_text(self, node_id: str, value: str) -> None:
        self._pending_ops.append(set_text_op(node_id, value))

    def set_prop(self, node_id: str, prop: str, value: Any) -> None:
        self._pending_ops.append(set_prop_op(node_id, prop, value))

    def replace_node(self, node_id: str, node: dict[str, Any]) -> None:
        self._pending_ops.append(replace_node_op(node_id, node))

    def drain_ops(self) -> list[PatchOp]:
        ops = list(self._pending_ops)
        self._pending_ops.clear()
        return ops

    async def flush(self) -> None:
        ops = self.drain_ops()
        if ops:
            await self._sender(patch_envelope(ops, request_id=self._request_id))
