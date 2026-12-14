# PyFront Browser Interoperability & Streaming Communication

All standard frontend browser capabilities are exposed through PyFront-owned Python APIs (`pyfront.browser`, `pf.rpc`, `pf.rpc_stream`, `pf.on_server_event`), backed internally by a thin Web Worker <-> main-thread DOM bridge (`bridge/worker.js` and `bridge/main.js`).

## Browser Storage, Navigation & Window APIs (`client/browser.py`)

- **Storage:** `pf.browser.storage` (`localStorage`) and `pf.browser.session_storage` (`sessionStorage`) with `get`, `get_async`, `set`, `remove`, and `clear`.
- **Document & History:** `pf.browser.document` (`theme`, `set_theme`, `toggle_theme`, `set_title`) and `pf.browser.location` (`navigate`, `replace`, `back`, `forward`, reactive `path` / `full_path` / `search`).
- **Window & Timers:** `await pf.browser.window_size()`, `pf.browser.scroll_to(x, y)`, `pf.browser.set_timeout(...)`, `pf.browser.set_interval(...)` (auto-cancelled when owning reactive `Scope` disposes).
- **Clipboard:** `await pf.browser.clipboard.copy_text(...)` and `read_text()`, raising explicit `PermissionError` if denied or unavailable instead of failing silently.

## Binary-First File APIs (`pf.browser.files` + `/_pyfront/upload`)

- **`pick(multiple=False, accept=(), max_size_bytes=...)`**: triggers native `<input type="file">`, validates extensions/MIME patterns and byte limits, and returns `BrowserFile` handles.
- **`read_bytes()` / `read_text()`**: reads file payloads as `ArrayBuffer` transferred via **Structured Clone Transferables** (`[arrayBuffer]`) between main thread and Web Worker without JSON base64 bloat.
- **`preview_url()` / `revoke_preview()`**: creates tracked `blob:` object URLs and revokes them on unmount/cleanup.
- **`upload(url="/_pyfront/upload", on_progress=...)`**: streams binary file payloads with `X-PyFront-Session-Id` / `X-PyFront-Session-Token` session authentication, Origin checks, server `max_upload_bytes` enforcement, SHA-256 verification, and optional `@app.upload` handling on CPython.
- **`download_bytes()` / `download_text()`**: transfers binary bytes back over `[arrayBuffer]` to trigger browser downloads and revokes temporary object URLs automatically.
- **Drag-and-Drop:** `on_drop` event handler prop on `Container`, `Card`, and `Column` delivering validated `ev.files` metadata.

## Scoped Browser Observers

- `pf.browser.observe_resize(target, cb)` (`ResizeObserver`)
- `pf.browser.observe_intersection(target, cb, threshold=0.0)` (`IntersectionObserver`)
- `pf.browser.observe_window_resize(cb)`
- `pf.browser.observe_scroll(cb)`
- `pf.browser.on_visibility_change(cb)`

Targets accept DOM node IDs, `test_id` strings, or mounted `VNode` instances. All observers defer registration via `on_mount` when invoked inside component setup and automatically disconnect both in Python (`Scope.on_cleanup`) and JS (`purgeSubtreeMaps`) on unmount.

## Streaming RPC & Server Push (`v2` WebSocket Protocol)

- **Streaming generators:** `@app.server` async generator functions stream indexed `rpc_stream` frames over `/_pyfront/rpc` consumed in browser Python via `async for chunk in pf.rpc_stream(...)`.
- **Cooperative cancellation:** `await stream.cancel()` sends `rpc_cancel`, cancelling the active server `asyncio.Task` and emitting `rpc_stream_end(cancelled=True)`.
- **Ordered server push:** `@app.server` handlers accepting `session` can call `await session.emit(event, payload)` to deliver sequence-numbered `server_event` messages to `pf.on_server_event(event, callback)` listeners.
