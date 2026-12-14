# PyFront Wire Protocol Specification (`v: 1`)

Every JSON message exchanged between the Python ASGI server and the browser runtime carries `"v": 1` for explicit protocol versioning and forward compatibility.

---

## 1. HTTP Bootstrap Endpoints

### `GET /` (and matched SPA routes)
Returns the minimal HTML5 document shell loading:
- Design-token & component stylesheet (`/_pyfront/assets/<css>`)
- Prebuilt SolidJS ESM runtime (`/_pyfront/assets/<js>`)
- `<meta name="pf-bootstrap" content="/_pyfront/bootstrap">`
- `<div id="pf-root"></div>`
- Recommended security headers: `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`, and configurable `Content-Security-Policy` (no `'unsafe-eval'`).

### `GET /_pyfront/bootstrap?path=/`
Creates an isolated `Session` on the server and returns JSON (`200 OK`, `Cache-Control: no-store`):

```json
{
  "v": 1,
  "session_id": "8e3d9f2a-4c1b-4c6e-9c9a-2f0a12345678",
  "session_token": "<32-byte urlsafe secret>",
  "path": "/",
  "title": "PyFront Demo",
  "theme": "light",
  "signals": {
    "count": 0,
    "name": ""
  },
  "tree": {
    "id": "pf-0",
    "type": "Page",
    "props": { "max_width": "1120px" },
    "events": {},
    "children": []
  }
}
```

---

## 2. WebSocket Transport (`WS /_pyfront/ws`)

### Handshake & Security
- Query params or subprotocol auth: `WS /_pyfront/ws?session_id=<id>` with token delivered via `Sec-WebSocket-Protocol` or initial auth frame (or query token over WSS, configurable; Phase 1 uses `session_id` + `session_token` verified against `SessionStore` before accepting/dispatching).
- **Origin Validation:** Server verifies `Origin` header matches the configured allowed origins (default: same host/port as request `Host` in dev; explicit allowlist in production). Mismatches close with `1008` (Policy Violation).
- **Max Frame Size:** Configurable limit (default `1_048_576` bytes / 1 MiB). Oversized frames close or return `PAYLOAD_TOO_LARGE`.

---

## 3. Client -> Server Messages

### `event` (Invoke a Server Callback)
```json
{
  "v": 1,
  "type": "event",
  "request_id": "req-1",
  "handler_id": "h_abc123",
  "event": {
    "name": "click",
    "target_id": "pf-0.2",
    "value": null
  },
  "signals": {
    "name": "Ada",
    "count": 3
  }
}
```
- `signals` carries only the signal IDs declared in `read=[...]` on that `server_action` (or explicitly bound input values), keeping payloads compact.

### `navigate` (Phase 2 Route Change)
```json
{
  "v": 1,
  "type": "navigate",
  "request_id": "req-2",
  "path": "/users/42",
  "query": { "tab": "activity" }
}
```

### `ping` (Heartbeat)
```json
{ "v": 1, "type": "ping", "ts": 1797000000 }
```

---

## 4. Server -> Client Messages

### `patch` (Targeted State & DOM Updates)
```json
{
  "v": 1,
  "type": "patch",
  "request_id": "req-1",
  "ops": [
    { "op": "set_signal", "id": "server_msg", "value": "Hello Ada!" },
    { "op": "set_prop", "node_id": "pf-0.2", "prop": "disabled", "value": false },
    { "op": "set_text", "node_id": "pf-0.1", "value": "Updated text" },
    { "op": "replace_node", "node_id": "pf-0.3", "node": { "...": "Element" } },
    { "op": "insert_child", "parent_id": "pf-0", "index": 2, "node": { "...": "Element" } },
    { "op": "remove_child", "node_id": "pf-0.4" }
  ]
}
```

### `stream_chunk` (Streaming AI / Progress Updates)
```json
{
  "v": 1,
  "type": "stream_chunk",
  "request_id": "req-1",
  "signal_id": "ai_reply",
  "mode": "append",
  "chunk": "token ",
  "done": false
}
```

### `navigate` (Server-Initiated Redirect / Route Tree Update)
```json
{
  "v": 1,
  "type": "navigate",
  "path": "/dashboard",
  "title": "Dashboard",
  "signals": {},
  "tree": { "...": "Element" }
}
```

### `error`
```json
{
  "v": 1,
  "type": "error",
  "request_id": "req-1",
  "code": "HANDLER_ERROR",
  "message": "An unexpected server error occurred.",
  "recoverable": true
}
```
Standard error codes: `INVALID_ENVELOPE`, `UNSUPPORTED_VERSION`, `UNAUTHORIZED`, `SESSION_EXPIRED`, `HANDLER_NOT_FOUND`, `VALIDATION_ERROR`, `HANDLER_ERROR`, `PAYLOAD_TOO_LARGE`.

### `pong`
```json
{ "v": 1, "type": "pong", "ts": 1797000000 }
```

---

## 5. Safe Expression AST & ClientAction Schema

Expressions (`Expr`) and local actions (`ClientAction`) are pure JSON data structures evaluated by the browser without `eval()` or `new Function()`.

### `Expr` Nodes
| Kind | Schema | Example |
|---|---|---|
| Literal | `{ "kind": "lit", "value": any }` | `{ "kind": "lit", "value": 1 }` |
| Signal Ref | `{ "kind": "ref", "id": "<signal_id>" }` | `{ "kind": "ref", "id": "count" }` |
| Event Value | `{ "kind": "event_value" }` | Current input element `.value` / `.checked` |
| String Concat | `{ "kind": "concat", "parts": [Expr, ...] }` | `pf.concat("Clicks: ", count)` |
| Whitelisted Op | `{ "kind": "op", "op": "<op>", "args": [Expr, ...] }` | `op` in `+`, `-`, `*`, `/`, `==`, `!=`, `<`, `<=`, `>`, `>=`, `and`, `or`, `not`, `if` |

### `ClientAction` Descriptors
| Kind | Schema | Behavior |
|---|---|---|
| `set_signal` | `{ "kind": "set_signal", "id": "<sig>", "value": Expr }` | Evaluates `Expr` and updates SolidJS signal locally. |
| `toggle_signal` | `{ "kind": "toggle_signal", "id": "<sig>" }` | Flips boolean signal locally. |
| `toggle_theme` | `{ "kind": "toggle_theme" }` | Toggles `data-pf-theme` (`light` <-> `dark`) and persists preference in `localStorage`. |
| `batch` | `{ "kind": "batch", "actions": [ClientAction, ...] }` | Runs multiple client actions inside SolidJS `batch()`. |
| `server` | `{ "kind": "server", "handler_id": "h_...", "read": ["sig1"] }` | Sends `event` frame over WebSocket with requested signal snapshot. |

### Event Binding Lists
An event binding (`on_click`, `on_input`, etc.) can execute a `ClientAction`, a `server` action, or a sequence `[ClientAction, server]` (e.g., optimistic local update followed by server persistence).

---

## 6. Reconnection & Expiry Semantics
1. If the WebSocket drops unexpectedly, the client enters `reconnecting` state and retries with jittered exponential backoff (`250ms`, `500ms`, `1s`, `2s`, capped at `10s`).
2. Local `ClientAction` interactions continue working offline while reconnecting.
3. If the server responds with `SESSION_EXPIRED`, the browser either triggers a fresh `/_pyfront/bootstrap` handshake (preserving route) or displays a non-destructive reconnect banner.
