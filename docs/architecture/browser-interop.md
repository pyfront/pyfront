# Internal Browser Interoperability Layer

**Status:** Implemented & Verified ([ADR-0009](../decisions/ADR-0009-browser-interop.md))

---

## 1. Responsibility Split

| Concern | Handled By | Mechanism |
|---|---|---|
| Component state, routing, forms, query cache, event callbacks | **Browser Python (Pyodide 314.0.8 Worker)** | Python functions, `Scope` & `State` graph |
| DOM creation, patching, event delegation, History API calls | **Internal JS Main-Thread Bridge (`bridge/main.js`, `bridge/worker.js`)** | Central `#pf-root` event delegation (`click`, `input`, `change`, `submit`, `Escape`) + `requestAnimationFrame` DOM patcher |
| Browser Web APIs (`pf.browser.*`) | **Python Wrappers -> JS Bridge** | Fire-and-forget / async JSON messages over `postMessage` + `popstate` sync |
| Backend CPython RPC (`await pf.rpc(...)`) | **Pyodide Worker -> ASGI Starlette WS** | Version 2 WebSocket JSON protocol directly from Worker |

---

## 2. Implemented Python `pf.browser` API Surface

- `pf.browser.storage` (`get`, `set`, `remove` backed by `localStorage`)
- `pf.browser.location` (`full_path`, `path`, `search`, `navigate(path)`, `replace(path)`, `back()`, `forward()`) synced reactively on `popstate`
- `pf.browser.document` (`theme`, `set_title(title)`, `set_theme(mode)`, `toggle_theme()`)
- `pf.browser.clipboard` (`await copy_text(text)`)
- `pf.browser.focus(node_id)` / `await pf.browser.sleep(seconds)`

---

## 3. Patch Protocol (Worker <-> Main Thread)

Each Python reactive flush batches mutations into one `postMessage` array applied in a single `requestAnimationFrame` pass:
- `mount(root_tree)` — Initial DOM construction.
- `set_text(node_id, value)` — `node.textContent = value` (XSS-safe; never `innerHTML`).
- `set_prop(node_id, prop, value)` — Safe attribute/property updates (`disabled`, `value`, `checked`, `aria-*`, validated inline `style`).
- `replace_node(node_id, node)` — Subtree swaps for `Show`, `Dynamic`, `ErrorBoundary`, and full-reorder `For`.
- `insert_child(parent_id, index, node)` / `remove_child(node_id)` — Surgical keyed DOM operations for `For`.
- `api_call` / `api_result` / `popstate` — Asynchronous browser Web API & History sync.

## 4. Zero `PyProxy` Leak Guarantee
All DOM event listeners live on the JS main thread (`#pf-root` delegation + `window` `popstate`/`keydown`) and emit serializable JSON event objects `{ handler_id, name, target_id, value, key }` to the Worker. PyFront creates zero per-element `PyProxy` event closures in JS memory.
