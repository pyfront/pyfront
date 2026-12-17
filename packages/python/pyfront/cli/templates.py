"""Project starter templates for `pyfront create <name> [--template ...]`."""

from __future__ import annotations

from dataclasses import dataclass

from pyfront.browser_runtime.assets import PYODIDE_VERSION

TEMPLATE_NAMES = ("minimal", "multipage", "dashboard", "ai", "advanced")


@dataclass(frozen=True, slots=True)
class ProjectTemplate:
    pyproject_toml: str
    pyfront_toml: str
    app_py: str
    client_main_py: str
    readme_md: str
    gitignore: str


_GITIGNORE = """.venv/
.pyfront/
__pycache__/
*.pyc
.pytest_cache/
"""


def _pyproject(slug: str, title: str) -> str:
    return f'''[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[project]
name = "{slug}"
version = "0.1.0"
description = "{title} built with PyFront"
requires-python = ">=3.11"
dependencies = [
    "pyfront-web>=0.1.0a2",
]
'''


def _pyfront_toml(slug: str, title: str, deps: list[str] | None = None) -> str:
    deps_block = ",\n".join(f'    "{d}"' for d in (deps or []))
    deps_formatted = f"[\n{deps_block}\n]" if deps_block else "[]"
    return f'''[app]
name = "{slug}"
title = "{title}"
client_entry = "client/main.py"

[runtime]
python = "3.14"
engine = "pyodide"
version = "{PYODIDE_VERSION}"
snapshot_cache = true
cdn_fallback = false
background_start = true
service_worker = true

[client]
dependencies = {deps_formatted}

[server]
dependencies = []
'''


def _readme(title: str, template: str) -> str:
    return f"""# {title}

Generated with PyFront (`template={template}`).

## Quickstart

Start the development server (first run automatically provisions and verifies required
Pyodide WebAssembly and client package caches):

```bash
pyfront dev app:app
```

To pre-download and verify all project runtime dependencies explicitly ahead of time:

```bash
pyfront setup
pyfront dev app:app --offline
```

Useful validation and diagnostics:

```bash
pyfront check app:app
pyfront doctor
```
"""


def build_template(slug: str, title: str, *, template: str = "minimal") -> ProjectTemplate:
    """Return all generated project files for a named `pyfront create` template."""
    if template not in TEMPLATE_NAMES:
        raise ValueError(f"Unknown template {template!r}; expected one of {TEMPLATE_NAMES}.")

    if template == "minimal":
        app_py = f'''"""Server-side CPython ASGI entrypoint for {title}."""

from __future__ import annotations

from pathlib import Path

import pyfront as pf

app = pf.App(
    title="{title}",
    client_file=Path(__file__).parent / "client" / "main.py",
    client_entry_fn="home",
)


@app.server("greet")
async def greet(name: str = "World") -> dict[str, str]:
    clean = name.strip() or "World"
    return {{"message": f"Hello, {{clean}} from CPython backend!"}}


if __name__ == "__main__":
    app.run()
'''
        client_py = f'''"""Browser-executed PyFront UI module (runs in Pyodide)."""

from __future__ import annotations

import pyfront as pf


def home() -> pf.VNode:
    count = pf.state(0)
    name = pf.state("")
    server_msg = pf.state("")

    async def ask_server() -> None:
        res = await pf.rpc("greet", name=name.peek())
        server_msg.set(res["message"])

    return pf.Page(
        pf.Card(
            pf.Column(
                pf.Heading("{title}", level=1),
                pf.Text(lambda: f"Browser Python count: {{count.value}} (0 server requests)"),
                pf.Row(
                    pf.Button("Increment", on_click=lambda: count.set(count.peek() + 1)),
                    pf.Input(
                        placeholder="Enter name...",
                        value=name,
                        on_input=lambda ev: name.set(ev.value or ""),
                    ),
                    pf.Button("Ask CPython", variant="secondary", on_click=ask_server),
                    gap="sm",
                ),
                pf.Show(
                    pf.Alert(server_msg, variant="info"),
                    when=lambda: bool(server_msg.value),
                ),
                gap="md",
            )
        )
    )
'''
    elif template == "multipage":
        app_py = f'''"""Multipage CPython backend for {title}."""

from __future__ import annotations

from pathlib import Path

import pyfront as pf

app = pf.App(
    title="{title}",
    client_file=Path(__file__).parent / "client" / "main.py",
    client_entry_fn="home",
)


@app.server("get_item")
async def get_item(item_id: int) -> dict[str, str | int]:
    return {{"id": item_id, "name": f"Resource #{{item_id}}", "status": "active"}}
'''
        client_py = f'''"""Multipage SPA client built cleanly with PyFront Router & Outlet."""

from __future__ import annotations

import pyfront as pf


def AppLayout() -> pf.VNode:
    return pf.Page(
        pf.Column(
            pf.Row(
                pf.Heading("{title}", level=2),
                pf.Row(
                    pf.Link("Home", to="/", exact=True),
                    pf.Link("Item #1", to="/items/1"),
                    pf.Link("About", to="/about"),
                    gap="sm",
                ),
                justify="between",
                align="center",
            ),
            pf.Divider(),
            pf.Outlet(),
            gap="md",
        )
    )


def index_page() -> pf.VNode:
    return pf.Card(pf.Text("Navigate pages locally without reloading or server round trips."))


def item_page(item_id: int) -> pf.VNode:
    item_query = pf.use_query(f"item:{{item_id}}", lambda: pf.rpc("get_item", item_id=item_id))
    return pf.Card(
        pf.Column(
            pf.Badge(f"Param item_id={{item_id}}", variant="primary"),
            pf.Text(
                lambda: f"Loaded: {{(item_query.data.value or {{}}).get('name', 'Loading...')}}"
            ),
            gap="sm",
        )
    )


def about_page() -> pf.VNode:
    return pf.Card(pf.Text("All routing executes inside Pyodide WebAssembly."))


router = pf.Router(layout=AppLayout)
router.add_route("/", index_page)
router.add_route("/items/{{item_id:int}}", item_page)
router.add_route("/about", about_page)


def home() -> pf.VNode:
    return router()
'''
    elif template == "dashboard":
        app_py = f'''"""Analytics dashboard CPython backend for {title}."""

from __future__ import annotations

from pathlib import Path

import pyfront as pf

app = pf.App(
    title="{title}",
    client_file=Path(__file__).parent / "client" / "main.py",
    client_entry_fn="home",
)


@app.server("metrics")
async def metrics() -> dict[str, object]:
    return {{
        "active_users": 1248,
        "uptime": "99.98%",
        "rows": [
            {{"id": 1, "service": "Worker Boot", "p95": "467 ms"}},
            {{"id": 2, "service": "RPC Transport", "p95": "83 ms"}},
        ],
    }}
'''
        client_py = f'''"""Reactive dashboard UI executing inside Pyodide."""

from __future__ import annotations

import pyfront as pf


def home() -> pf.VNode:
    q = pf.use_query("dashboard:metrics", lambda: pf.rpc("metrics"))
    filter_text = pf.state("")

    def _filtered_rows():
        rows = (q.data.value or {{}}).get("rows", [])
        term = filter_text.value.strip().lower()
        return [r for r in rows if not term or term in str(r["service"]).lower()]

    return pf.Page(
        pf.Column(
            pf.Row(
                pf.Heading("{title}", level=1),
                pf.Button(
                    "Refresh",
                    variant="secondary",
                    on_click=lambda: q.refetch(bypass_cache=True),
                ),
                justify="between",
                align="center",
            ),
            pf.Grid(
                pf.Card(
                    pf.Text("Active Users", muted=True),
                    pf.Heading(
                        lambda: str((q.data.value or {{}}).get("active_users", "-")),
                        level=2,
                    ),
                ),
                pf.Card(
                    pf.Text("Availability", muted=True),
                    pf.Heading(lambda: str((q.data.value or {{}}).get("uptime", "-")), level=2),
                ),
                columns=2,
            ),
            pf.Input(
                placeholder="Filter services locally...",
                value=filter_text,
                on_input=lambda ev: filter_text.set(ev.value or ""),
            ),
            pf.Table([("service", "Service"), ("p95", "Latency p95")], rows=_filtered_rows),
            gap="md",
        )
    )
'''
    elif template == "ai":
        app_py = f'''"""Streaming AI assistant CPython backend for {title}."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import pyfront as pf

app = pf.App(
    title="{title}",
    client_file=Path(__file__).parent / "client" / "main.py",
    client_entry_fn="home",
)


@app.server("stream_reply")
async def stream_reply(prompt: str) -> AsyncIterator[str]:
    clean = prompt.strip() or "PyFront"
    for token in ("CPython ", "stream ", "response ", f"for: {{clean}}"):
        await asyncio.sleep(0.05)
        yield token
'''
        client_py = f'''"""Streaming AI chat UI executing inside Pyodide."""

from __future__ import annotations

import pyfront as pf


def home() -> pf.VNode:
    prompt = pf.state("")
    output = pf.state("")
    streaming = pf.state(False)

    async def send_prompt() -> None:
        streaming.set(True)
        output.set("")
        try:
            async for chunk in pf.rpc_stream("stream_reply", prompt=prompt.peek()):
                output.update(lambda prev, c=chunk: prev + str(c))
        finally:
            streaming.set(False)

    return pf.Page(
        pf.Card(
            pf.Column(
                pf.Heading("{title}", level=1),
                pf.Textarea(
                    label="Prompt",
                    value=prompt,
                    on_input=lambda ev: prompt.set(ev.value or ""),
                ),
                pf.Button(
                    lambda: "Streaming..." if streaming.value else "Generate Stream",
                    disabled=streaming,
                    on_click=send_prompt,
                ),
                pf.Show(pf.Alert(output, title="Response"), when=lambda: bool(output.value)),
                gap="md",
            )
        )
    )
'''
    else:  # "advanced"
        app_py = f'''"""Advanced CPython application backend for {title}."""

from __future__ import annotations

from pathlib import Path

import pyfront as pf

app = pf.App(
    title="{title}",
    client_file=Path(__file__).parent / "client" / "main.py",
    client_entry_fn="home",
)


@app.server("submit_record")
async def submit_record(title: str, session: pf.Session) -> dict[str, object]:
    items = list(session.data.get("records", []))
    items.append({{"id": len(items) + 1, "title": title}})
    session.data["records"] = items
    return {{"records": items}}
'''
        client_py = f'''"""Advanced PyFront UI demonstrating forms, error boundaries, and toasts."""

from __future__ import annotations

import pyfront as pf


def home() -> pf.VNode:
    form = pf.FormState({{"title": ("", [pf.required(), pf.min_length(3)])}})
    records = pf.state([])

    async def on_submit(_ev: pf.DOMEvent) -> None:
        async def _send(vals: dict[str, str]) -> None:
            res = await pf.rpc("submit_record", title=vals["title"])
            records.set(res["records"])
            form.reset()
            pf.push_toast("Record saved to session.", variant="success")

        await form.submit(_send)

    return pf.Page(
        pf.Column(
            pf.Heading("{title}", level=1),
            pf.ErrorBoundary(
                pf.Card(
                    pf.Form(
                        pf.Input(
                            label="Record Title",
                            value=form.field("title").value_state,
                            error=form.field("title").error_state,
                            on_input=lambda ev: form.field("title").set_value(ev.value or ""),
                        ),
                        pf.Button("Save Record", type="submit", disabled=form.submitting),
                        on_submit=on_submit,
                    ),
                    pf.Table([("id", "ID"), ("title", "Title")], rows=records),
                ),
                fallback=lambda exc, reset: pf.Alert(
                    pf.Text(str(exc)),
                    pf.Button("Reset", on_click=reset),
                    variant="danger",
                ),
            ),
            pf.ToastContainer(),
            gap="md",
        )
    )
'''

    return ProjectTemplate(
        pyproject_toml=_pyproject(slug, title),
        pyfront_toml=_pyfront_toml(slug, title),
        app_py=app_py,
        client_main_py=client_py,
        readme_md=_readme(title, template),
        gitignore=_GITIGNORE,
    )
