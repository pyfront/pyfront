# ADR-0002: Backend ASGI Server & Concurrency Model (Starlette + Uvicorn)

**Status:** Accepted (Phase 0)\
**Date:** 2026-12-12

## Context
PyFront needs a modern Python 3.11+ HTTP + WebSocket server that integrates cleanly with the Python ecosystem (FastAPI, Pydantic, SQLAlchemy, ML libraries), supports async streaming and concurrent isolated user sessions, and never stalls the event loop on synchronous user callbacks.

## Options Evaluated
1. **Raw `asyncio` / `http.server` + `websockets`**
   - *Pros:* Minimal dependencies.
   - *Cons:* Reimplements HTTP routing, static file serving, MIME types, middleware, CORS/Origin checks, multipart file uploads, and ASGI compatibility.
2. **FastAPI as a mandatory core dependency**
   - *Pros:* Built-in OpenAPI and Pydantic dependency injection.
   - *Cons:* Adds unnecessary overhead to core PyFront when apps only use PyFront pages/callbacks; FastAPI already builds on Starlette.
3. **Starlette + Uvicorn (Core), with first-class FastAPI interoperability**
   - *Pros:* Lightweight, battle-tested ASGI foundation with native WebSocket, HTTP, StaticFiles, Middleware, and lifespan support. Because FastAPI is a Starlette subclass/ASGI app, PyFront can mount onto FastAPI or mount FastAPI sub-apps (`app.mount("/api", fastapi_app)`) with zero impedance mismatch. Uses `anyio.to_thread.run_sync` (already part of Starlette's stack) to offload synchronous Python callbacks onto worker threads automatically.
   - *Cons:* Pydantic/OpenAPI routes require user-installed FastAPI or Pydantic when desired (kept optional or cleanly integrated).

## Decision
Use **Starlette** and **Uvicorn** (with WebSocket support) as PyFront's core ASGI server stack on **Python 3.11+**.

- Asynchronous Python callbacks (`async def`) execute on the ASGI event loop.
- Synchronous Python callbacks (`def`) are detected via `inspect.iscoroutinefunction` and offloaded via `anyio.to_thread.run_sync` so they never block other sessions or heartbeats.
- PyFront exposes standard ASGI compatibility (`app.asgi_app`) so developers can compose FastAPI APIs, custom Starlette middleware, auth providers, and existing Python backends directly.

## Consequences
- Core Python dependencies remain small and standard-aligned (`starlette`, `uvicorn[standard]`).
- Session state and WebSocket connection registries must be async-safe and scoped per `session_id` (no shared global mutable state).
- Horizontal scaling requires sticky sessions or an external `SessionStore` backend (interface defined in Phase 1/2; Redis adapter planned later).

## Re-evaluation Trigger
Re-evaluate if PyFront requires custom HTTP/3 or multi-worker shared-memory primitives beyond standard ASGI + external `SessionStore` patterns.
