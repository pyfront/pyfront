# PyFront Client/Server State Model

PyFront enforces a **two-tier state architecture** so developers get instant browser reactivity for UI state and clean async Python execution for backend logic.

---

## 1. Tier 1: Client-Side State (`Signal`, `Expr`, `ClientAction`)

### `pf.signal(initial, *, name=None)`
Creates a typed reactive handle (`Signal[T]`) scoped to the page/session render:
- Serialized into the bootstrap `signals` dictionary (`{ sig_id: initial_value }`).
- Instantiated in the browser as a SolidJS `createSignal(initial_value)`.
- **No network round trip** occurs when a `ClientAction` updates a signal or when a component prop/text reads a signal.

### Safe Expressions (`Expr`)
Signals support safe declarative expressions using Python operators or `pf.expr` / `pf.concat`:
- Arithmetic: `+`, `-`, `*`, `/`
- Comparison: `==`, `!=`, `<`, `<=`, `>`, `>=`
- Boolean / Conditional: `&` (and), `|` (or), `~` (not), `pf.when(cond, if_true, if_false)`
- String formatting: `pf.concat("Clicks: ", count)` or passing multiple parts to `pf.Text("Clicks: ", count)`

Every expression compiles to a **finite JSON AST** (e.g., `{"kind": "op", "op": "+", "args": [{"kind": "ref", "id": "count"}, {"kind": "lit", "value": 1}]}`). The browser evaluates it using a strict whitelisted interpreter — **zero `eval()`**.

### Client Actions (`ClientAction`)
Mutations that execute purely in the browser:
- `count.set(count + 1)`
- `count.set(0)`
- `is_open.toggle()`
- `pf.toggle_theme()`
- `pf.batch(action1, action2)`

When passed to `on_click=...` or `on_input=...` (e.g. `pf.Input(value=name, on_input=name.bind())`), the browser updates local state synchronously on the next microtask/frame with **0 ms server latency**.

---

## 2. Tier 2: Server-Side State & Callbacks (`Session` + `EventContext`)

When an event needs Python logic (database query, Pydantic validation, LLM/ML inference, file I/O, auth), pass a Python callable (`def` or `async def`) or `pf.server_action(fn, read=[...])`:

```python
async def save_profile(ctx: pf.EventContext) -> None:
    name = str(ctx.signals["name"]).strip()
    if not name:
        ctx.set_signal("error_msg", "Name is required.")
        return
    # Run DB / async Python logic here
    ctx.session.data["saved_name"] = name
    ctx.set_signal("error_msg", "")
    ctx.set_signal("status", f"Saved {name} on server!")
```

### `EventContext` Contract
- `ctx.session_id: str` — Active session identifier.
- `ctx.session: Session` — Isolated per-session state container (`ctx.session.data: dict[str, Any]`).
- `ctx.signals: dict[str, Any]` — Snapshot of signal values declared in `read=[...]` (or current known client event payload / subscribed signals).
- `ctx.event: EventPayload` — Event metadata (`type`, `value`, `target_id`).
- `ctx.set_signal(signal_or_id, value)` — Queues a `set_signal` patch to push to this session's browser.
- `ctx.patch_prop(node_id, prop, value)` / `ctx.replace(node_id, element)` — Targeted DOM/tree patches (Phase 1/2).
- `await ctx.flush()` — Flushes queued patches immediately mid-callback (essential for streaming AI/progress updates!).

### Event Loop Safety (Concurrency)
- `async def` callbacks are awaited directly on Starlette/AnyIO's event loop.
- Synchronous `def` callbacks are executed via `await anyio.to_thread.run_sync(...)` so blocking Python work does not freeze other WebSocket sessions.

---

## 3. Session Isolation & Scaling Model

1. **Per-Connection Isolation:** Each browser session obtains a fresh `Session` created by `SessionStore`. Application module globals are never used to store per-user UI state.
2. **Session Lifecycle:**
   - Created on `GET /_pyfront/bootstrap` with a `session_id` (UUID4) and `session_token` (`secrets.token_urlsafe(32)`).
   - Authenticated on `WS /_pyfront/ws`.
   - Protected by idle TTL (`default: 1800s`) with background cleanup of expired sessions and their callback registries.
3. **Pluggable `SessionStore` Protocol:**
   - Phase 1 ships `InMemorySessionStore` (single-process dev/small prod).
   - Phase 2+ defines an async `SessionStore` protocol (`get`, `create`, `touch`, `delete`) so multi-worker deployments can back sessions with Redis or sticky-session routing (documented in Deployment Guide).

---

## 4. Complete Phase 1 API Example

```python
import pyfront as pf

app = pf.App(title="PyFront Counter & Greeter")

@app.page("/")
def home() -> pf.Element:
    count = pf.signal(0, name="count")
    name = pf.signal("", name="name")
    server_msg = pf.signal("Click 'Ask Server' to run Python.", name="server_msg")

    async def ask_server(ctx: pf.EventContext) -> None:
        who = str(ctx.signals.get("name", "")).strip() or "Developer"
        clicks = int(ctx.signals.get("count", 0))
        ctx.set_signal(server_msg, f"Hello {who}! Python recorded {clicks} local clicks.")

    return pf.Page(
        pf.Card(
            pf.Row(
                pf.Heading("PyFront Phase 1 Demo", level=1),
                pf.Button("Toggle Theme", variant="ghost", on_click=pf.toggle_theme()),
                justify="between",
            ),
            pf.Text("Local counter (0 server round trips): ", count),
            pf.Row(
                pf.Button("Increment", on_click=count.set(count + 1)),
                pf.Button("Reset", variant="secondary", on_click=count.set(0)),
            ),
            pf.Input(
                label="Your Name",
                placeholder="Enter name...",
                value=name,
                on_input=name.bind(),
            ),
            pf.Button(
                "Ask Python Server",
                on_click=pf.server_action(ask_server, read=[name, count]),
            ),
            pf.Text(server_msg, muted=True),
        ),
        title="PyFront Demo",
    )
```
