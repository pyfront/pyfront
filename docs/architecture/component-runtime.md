# Python Component Runtime Specification

**Status:** Implemented & Verified (Phases D–F: Pyodide 314.0.8 Web Worker Runtime)

---

## 1. Developer Experience (Real Browser-Executed Python)

Because component code executes directly inside Pyodide (CPython `3.14.2` WebAssembly), developers write ordinary Python lambdas, closures, state, forms, routing, context, lifecycle hooks, and event handlers:

```python
import pyfront as pf

@pf.component
def CounterCard() -> pf.VNode:
    count = pf.state(0)
    return pf.Card(
        pf.Heading("Welcome to PyFront", level=2),
        pf.Text(lambda: f"Count: {count.value}"),
        pf.Show(pf.Badge("Even", variant="success"), when=lambda: count.value % 2 == 0),
        pf.Button("Increment", on_click=lambda: count.update(lambda n: n + 1)),
    )
```

---

## 2. Fine-Grained Python Dependency Tracking & Lifecycle

1. `pf.state(initial)` returns a `State[T]` (`State.value` tracks dependencies, `State.peek()` reads untracked).
2. `pf.computed(fn)` lazily caches derived values until upstream dependencies invalidate.
3. `pf.effect(fn)` re-runs automatically on dependency mutation; `pf.batch()` coalesces updates into one patch flush.
4. **Scoped Lifecycle (`Scope`, `on_mount`, `on_cleanup`):** Every `Show`, `Dynamic`, `ErrorBoundary`, `Provider`, `Router` outlet, and `For` item owns a child `Scope`. When a branch unmounts or navigates away, `Scope.dispose()` cleans up effects, event handler IDs (`pyh_*`), and cleanup callbacks automatically.
5. **Phase F Composition Subsystems (`browser_runtime/client/`):**
   - `router.py`: `Router`, `Route`, `RouteGroup`, `Outlet`, `Link`, `navigate`, `use_route`, `use_params`, `use_search_params` (typed params, persistent nested layouts, route guards, History `pushState`/`popstate`).
   - `context.py`: `create_context`, `Provider`, `use_context` (propagated through `Scope._contexts` across lazy `Dynamic` / `Outlet` updates).
   - `forms.py`: `Form`, `FieldState`, `FormState`, validators (`required`, `min_length`, `email_validator`), dirty/touched tracking, async submission.
   - `query.py`: `use_query`, `QueryResource`, `invalidate_query`, `clear_query_cache` (TTL caching + reactive loading/error states).
   - `motion.py`: `Transition` (`fade`, `slide-up`, `scale` CSS animations respecting `prefers-reduced-motion`).
   - `components.py`: Core 11 components plus `For`, `Dynamic`, `ErrorBoundary`, `@component`, `Grid`, `Divider`, `Badge`, `Alert`, `Spinner`, `Progress`, `Textarea`, `Checkbox`, `Select`, `Switch`, `Tabs`, `Modal`, `ToastContainer`/`push_toast`, `Table`, `Navigation`, `Sidebar`, and allowlisted `CustomElement`.

---

## 3. Two-Target Boundary & Legacy Archival

- `pyfront` (`import pyfront as pf`) exports the unified Python-native (`VNode`) API.
- Archived Phase 1 SolidJS (`Element`) bindings remain isolated under `pyfront.legacy` (`runtime="legacy"` with `DeprecationWarning`).
