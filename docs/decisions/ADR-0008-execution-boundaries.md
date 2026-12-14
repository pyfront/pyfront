# ADR-0008: Two-Target Python Execution Boundaries (`@pf.client` vs. `@pf.server`)

**Status:** Accepted (Phase C)\
**Date:** 2026-12-12

## Context
Running CPython (Pyodide) in the browser enables frontend logic to execute in Python, but not all Python code can or should run in WebAssembly. Database drivers, filesystem paths, private API keys, ML model weights, and authorization checks must execute exclusively on the trusted Python ASGI backend, whereas UI state, local event handlers, form validation, and derived state should run in browser Python with zero server round trips.

## Decision
Establish an **explicit, statically clear two-target Python execution model** with zero silent function pickling or implicit server->client code leakage:

1. **Client Target (Browser Pyodide Worker):**
   - Page/component rendering (`@app.page` / component functions), local reactive state (`pf.state`), derived values, conditional/list rendering, local event handlers (`@pf.client` or component callbacks), client validation, animations, and 2D/3D scene controllers.
   - Packaged as explicit client Python modules (e.g., `client/` or `@pf.client` modules/app bundles) served to the browser Worker.
   - **Never receives server secrets, DB handles, or server-only modules.**

2. **Server Target (`@pf.server` on CPython ASGI Backend):**
   - Explicitly decorated async/sync Python RPC functions (`@app.server` / `@pf.server`) registered on the ASGI `App` at startup.
   - Receive validated JSON arguments + an isolated server `RequestContext` / `Session` (`session_id`, `session.data`, auth identity), never raw browser DOM handles.
   - Synchronous `@pf.server` functions continue to execute via `anyio.to_thread.run_sync` so the ASGI event loop never stalls.

3. **Boundary Crossing Contract:**
   - Only **typed JSON-serializable payloads** (or binary `bytes` / streaming chunks) cross the WebSocket/HTTP boundary between browser Python and server Python.
   - **No `pickle`, no bytecode serialization, no shipping arbitrary closure globals.**
   - Unhandled `@pf.server` exceptions return structured `ErrorCode` envelopes (`HANDLER_ERROR`, `VALIDATION_ERROR`, `UNAUTHORIZED`) raised as a clean `PyFrontServerError` inside browser Python (sanitized when `debug=False`).

## Consequences
- Application developers cannot accidentally ship database passwords or server modules into the browser bundle.
- Client interactions execute at `~0.3 ms` locally with `0` network traffic, while server calls remain explicit `await` calls (`await load_user(user_id)`).
- Existing Phase 1 `Session`, `InMemorySessionStore`, token verification, and `Origin` checks remain the exact security perimeter for `@pf.server`.
