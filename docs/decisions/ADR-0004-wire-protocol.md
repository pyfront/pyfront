# ADR-0004: Versioned Client-Server Wire Protocol (v1)

**Status:** Accepted (Phase 0)\
**Date:** 2026-12-12

## Context
PyFront needs a resilient, compact, secure, and versioned communication protocol between the Python ASGI server and the browser SolidJS runtime. Full-tree retransmission on every interaction hurts latency and bandwidth, while untyped ad-hoc messages lead to brittle synchronization bugs.

## Options Evaluated
1. **HTTP-only Polling / REST per interaction**
   - *Pros:* Stateless HTTP.
   - *Cons:* Poor ergonomics for server-pushed progress, streaming AI responses, and real-time updates; higher connection overhead.
2. **Full Component-Tree Diffing over WebSocket**
   - *Pros:* Simple server mental model.
   - *Cons:* Wastes CPU and bandwidth serializing large unchanged subtrees.
3. **HTTP Bootstrap + Versioned WebSocket Targeted Patch Protocol (`v: 1`)**
   - *Pros:* Fast initial bootstrap payload (tree + initial signals + session token), followed by persistent WebSocket transport for targeted patches (`set_signal`, `set_prop`, `set_text`, `replace_node`, `insert_child`, `remove_child`), streaming chunks (`stream_chunk`), and client events. Supports automatic reconnection and explicit protocol versioning.
   - *Cons:* Requires session lifecycle management, heartbeat/reconnect logic, and WebSocket security validation.

## Decision
Implement **PyFront Wire Protocol v1** (`"v": 1` on every envelope):
- **Bootstrap:** `GET /_pyfront/bootstrap?path=...` returns the initial serialized route tree, initial signal map, active theme, `session_id`, and a cryptographically random `session_token` (`secrets.token_urlsafe(32)`).
- **Real-time Channel:** `WS /_pyfront/ws?session_id=...` authenticated via the session token and validated against `Origin` headers and configurable max payload size.
- **Targeted Updates:** Server callbacks emit minimal patch arrays rather than full-page payloads.
- **Graceful Fallback / Reconnect:** Exponential backoff reconnect on transient socket drops; clean re-bootstrap notice if a session has expired.

Full message schemas are specified in [protocol.md](../protocol.md).

## Consequences
- Every protocol message is validated at both ends; malformed or oversized frames are rejected with structured error codes.
- Handler IDs are registered per session and checked on dispatch — clients can only invoke callbacks bound to components in their active session, never arbitrary Python callables.

## Re-evaluation Trigger
Re-evaluate adding MessagePack/CBOR binary framing (as an opt-in negotiation in `v: 2`) only if Phase 3/4 benchmarks (e.g., high-frequency telemetry or large 3D scene updates) demonstrate JSON serialization is a measurable bottleneck.
