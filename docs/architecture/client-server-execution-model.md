# Client-Server Execution & Two-Target Protocol Model (Phase C)

**Status:** Recommended Architecture ([ADR-0008](../decisions/ADR-0008-execution-boundaries.md))

---

## 1. Two-Target Python Boundary

```text
+----------------------------------+        WebSocket / HTTP JSON RPC       +----------------------------------+
|   BROWSER TARGET (Pyodide Wasm)  | <====================================> |  SERVER TARGET (CPython ASGI)    |
|----------------------------------|    {v:2, type:"rpc", fn, args, token}  |----------------------------------|
| - @app.page / UI components      |                                        | - @app.server / @pf.server       |
| - pf.state / pf.derived          |    {v:2, type:"rpc_result", value}     | - Database / SQLAlchemy / ORM    |
| - Client event handlers          |    {v:2, type:"rpc_stream", chunk}     | - ML / PyTorch / LLM inference   |
| - Client validation & formatting |    {v:2, type:"rpc_error", code}      | - Secrets / Auth / File I/O      |
+----------------------------------+                                        +----------------------------------+
```

### Explicit Boundary Rules
1. **Never pickle or transmit arbitrary Python functions/closures across the wire.**
2. **Client code packaging:** Only modules explicitly designated for the UI/client target (or `@app.page` UI trees and `@pf.client` handlers) are served to the browser Pyodide Worker. Server-only modules (`db.py`, `secrets`, `auth_backend.py`) stay strictly on the server filesystem.
3. **Server RPC (`@app.server` / `@pf.server`):**
   - Server functions are registered in an explicit server registry (`server_handlers[fn_name]`) at app startup.
   - Browser Python calls `await server_fn(arg1, arg2)` via a generated/bound proxy stub that sends `{ "v": 2, "type": "rpc", "call_id": "...", "fn": "...", "args": [...] }` over the authenticated WebSocket session.
   - Sync `@pf.server` functions offload via `anyio.to_thread.run_sync`; async functions `await` on the Starlette event loop.
   - Return values and streamed chunks resolve back into the awaiting Python coroutine inside Pyodide!

---

## 2. Preserved Phase 1 Security Controls
- Cryptographically random `session_id` + `session_token` (`secrets.token_urlsafe(32)` + `hmac.compare_digest`).
- Strict WebSocket `Origin` validation and `max_ws_bytes` frame limit.
- Server `Session` isolation (`InMemorySessionStore` + pluggable `SessionStore` protocol) — browser Python cannot read or mutate another user's `Session.data`.
- Sanitized error propagation: unhandled server tracebacks stay in server logs when `debug=False`; browser Python receives `PyFrontServerError(code, message)`.
