# Multipage Apps, Reactive State, Forms & Browser APIs

All examples below use verified `0.1.0a0` public APIs executed directly inside Pyodide in the browser Web Worker.

## Reactive State, Computed Values & Server Queries

```python
import pyfront as pf

app = pf.App(title="State & Query Demo")

@app.server
async def fetch_greeting(name: str) -> dict[str, str]:
    return {"greeting": f"Hello from CPython, {name}!"}

@app.page("/")
def home():
    name = pf.state("PyFront")
    upper = pf.computed(lambda: name.value.upper())
    query = pf.use_query(
        key=lambda: f"greet:{name.value}",
        fetcher=lambda: pf.rpc("fetch_greeting", name.value),
        ttl=10.0,
    )

    return pf.Page(
        pf.Column(
            pf.Heading(lambda: f"Hello {upper.value}"),
            pf.Input(
                label="Developer Name",
                value=name,
                on_input=lambda ev: name.set(str(ev.value)),
            ),
            pf.Show(
                pf.Text(lambda: str((query.data.value or {}).get("greeting", ""))),
                when=lambda: not query.loading.value and query.data.value is not None,
                fallback=pf.Spinner(),
            ),
        )
    )
```

## Multipage Routing with Nested Persistent Layout

```python
import pyfront as pf

app = pf.App(title="Multipage App")

def shell_layout():
    return pf.Column(
        pf.Row(
            pf.Link("Home", to="/"),
            pf.Link("Item 42", to="/items/42"),
            gap="md",
        ),
        pf.Outlet(),
    )

def item_page():
    params = pf.use_params()
    return pf.Card(pf.Text(lambda: f"Inspecting item #{params.get('item_id')}"))

@app.page("/")
def home():
    return pf.Page(
        pf.Router(
            pf.RouteGroup(
                "/",
                layout=shell_layout,
                routes=[
                    pf.Route("/", component=lambda: pf.Text("Dashboard Overview")),
                    pf.Route("/items/<item_id:int>", component=item_page),
                ],
            )
        )
    )
```

## Forms & Validation

```python
import pyfront as pf

form = pf.FormState(
    initial={"email": ""},
    validators={"email": [pf.required(), pf.email_validator()]},
)
```

Bind `pf.Input(value=form.field("email").value, error=form.field("email").error, on_input=lambda e: form.set_value("email", e.value))` inside a `pf.Form(on_submit=...)` block. For working multi-route forms, modals, tables, and browser observers, see [examples/multipage-app/app.py](../../examples/multipage-app/app.py) and [Browser Files Guide](browser-files.md).
