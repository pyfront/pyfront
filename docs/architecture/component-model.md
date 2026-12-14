# PyFront Component API Specification (Phase 1 `Element` Spec)

> [!NOTE]
> **Historical Phase 1 Reference:** The immutable `Element` IR and SolidJS `<ErrorBoundary>` details below apply to the archived Phase 1 renderer (`runtime="legacy"`). For the active Python-native Web Worker `VNode` component system, `pf.state()`, and Python `ErrorBoundary`, see [component-runtime.md](component-runtime.md) and [public-api-reference.md](../api/public-api-reference.md).

## 1. Design Principles
- **Pythonic & Predictable:** Components are plain Python functions or factory helpers returning an immutable/serializable `Element` node — no metaclasses, no AST bytecode rewriting, no hidden stack-frame globals.
- **Typed Parameters:** Every component accepts explicit keyword arguments with PEP 484 type annotations so editors (Pyright/Pylance) provide full autocomplete.
- **Composition via `*children` & Named Slots:** Positional arguments represent children; keyword arguments represent props, event handlers, styling overrides, and optional named slots (e.g. `header=...`, `footer=...`).

---

## 2. Core Data Model (`Element`)

```python
@dataclass(frozen=True, slots=True)
class Element:
    type: str                          # e.g. "Column", "Button", "Text"
    id: str                            # Stable or deterministic per-render node ID
    props: dict[str, Any]              # Serializable props & reactive Expr refs
    events: dict[str, EventBinding]    # ClientAction or server handler IDs
    children: tuple[Element | str | Expr, ...]
    slots: dict[str, Element]          # Optional named slots
    key: str | None = None             # Reconciliation key for lists/For
```

### Node ID Assignment
- During tree serialization for a render pass, deterministic structural IDs (`pf-0`, `pf-0.1`, or explicit `key` overrides) are assigned alongside an explicit `handlers` registry mapping `handler_id -> Callable` on the server session.
- `handlers` never leave the Python server; only opaque `handler_id` references (`"h_<token>"`) are serialized to the browser.

---

## 3. Authoring Patterns

### Function Components
```python
import pyfront as pf

def WelcomeCard(name: str, subtitle: str = "Build something amazing.") -> pf.Element:
    return pf.Card(
        pf.Heading(f"Welcome, {name}", level=2),
        pf.Text(subtitle, muted=True),
        padding="lg",
    )
```

### Conditional Rendering (`pf.Show`)
Evaluates a reactive boolean `Signal` or `Expr` in the browser without a server round trip:
```python
is_open = pf.signal(False, name="is_open")

pf.Show(
    when=is_open,
    children=pf.Text("Panel is visible"),
    fallback=pf.Text("Panel is hidden"),
)
```

### List Rendering (`pf.For` — Phase 2)
Keyed reactive iteration over list signals or server-populated collections:
```python
pf.For(each=items_signal, key="id", render=lambda item: pf.Text(item["label"]))
```

### Error Boundaries (`pf.ErrorBoundary` — Phase 2)
Wraps subtrees in SolidJS `<ErrorBoundary>` so a failure inside one widget renders a graceful fallback rather than blanking the page.

---

## 4. Phase 1 Core Component Inventory

| Component | Purpose | Key Props (Phase 1) |
|---|---|---|
| `pf.Page` | Root page container (title, theme, layout wrapper) | `title: str`, `max_width: str = "1120px"`, `padding: str = "lg"` |
| `pf.Container` | Centered responsive width-constrained container | `max_width: str = "1120px"`, `padding: str = "md"` |
| `pf.Card` | Elevated surface card with border/radius tokens | `padding: str = "lg"`, `variant: Literal["default", "elevated", "outlined"] = "default"` |
| `pf.Column` | Vertical flex container | `gap: str = "md"`, `align: str = "stretch"`, `justify: str = "start"` |
| `pf.Row` | Horizontal flex container (wraps cleanly on small screens) | `gap: str = "md"`, `align: str = "center"`, `justify: str = "start"`, `wrap: bool = True` |
| `pf.Stack` | General flex stack (`direction="vertical" \| "horizontal"`) | `direction`, `gap`, `align`, `justify` |
| `pf.Heading` | Semantic heading (`<h1>`–`<h6>`) | `level: Literal[1, 2, 3, 4, 5, 6] = 1` |
| `pf.Text` | Paragraph or inline text supporting mixed strings & `Signal`/`Expr` | `muted: bool = False`, `size: Literal["sm", "md", "lg"] = "md"`, `as_: Literal["p", "span", "code"] = "p"` |
| `pf.Button` | Accessible `<button>` with variants and loading/disabled state | `variant: Literal["primary", "secondary", "ghost", "danger"] = "primary"`, `disabled: bool \| Expr = False`, `on_click: Action \| None = None` |
| `pf.Input` | Accessible labeled `<input>` with reactive value & change/input events | `label: str \| None = None`, `placeholder: str = ""`, `type: str = "text"`, `value: str \| Signal \| Expr = ""`, `on_input`, `on_change`, `error: str \| Signal \| Expr \| None = None` |
| `pf.Show` | Client-reactive conditional branch | `when: bool \| Signal \| Expr`, `fallback: Element \| None = None` |

---

## 5. Styling Props & Escape Hatch
Every visual component accepts optional:
- `class_name: str | None = None`
- `style: dict[str, str | int | float] | None = None` (validated against safe CSS property rules; no `expression()`/`url(javascript:...)`)
- `test_id: str | None = None` (maps to `data-testid` for Playwright testing)

---

## 6. Custom Component Extension Contract (Phase 3)
Advanced developers can register custom TypeScript/SolidJS components without modifying PyFront's core:
1. Python side subclasses or calls `pf.custom_component(tag="my-chart", module="/static/my-chart.js", props_schema=...)`.
2. Browser runtime dynamically imports the ESM module and passes `{ props, signals, emitEvent, children }` into the custom component's mount/Solid render adapter.
