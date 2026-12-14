# Getting Started with PyFront

## Prerequisites

- Python 3.11 or newer (`3.14` verified locally; `3.11` and `3.14` configured in CI).
- Modern desktop browser supporting WebAssembly, Web Workers, and IndexedDB.

## Install & Fetch Self-Hosted Runtime

> **Package Distribution vs. Import Namespace:** PyFront's package-index distribution name is **`pyfront-web`** (`pip install pyfront-web` / `uv pip install pyfront-web` once published), while the Python import namespace (`import pyfront`) and CLI command (`pyfront`) remain `pyfront`. *(Pre-PyPI alpha `0.1.0a0` can also be installed from source or a local `.whl`/`.tar.gz`.)*

```bash
uv pip install pyfront-web
pyfront runtime fetch
pyfront doctor
```

`pyfront runtime fetch` downloads and SHA-256 verifies self-hosted Pyodide `314.0.8` WebAssembly assets into your local cache (`~/.cache/pyfront/runtime/pyodide/314.0.8` on Linux/macOS, `%LOCALAPPDATA%\pyfront\runtime\pyodide\314.0.8` on Windows, or `.pyfront/runtime/pyodide/314.0.8` with `--project`) so ordinary development and production apps need neither `npm` nor external CDNs.

## Create a New Application

```bash
pyfront create my-app --template minimal
cd my-app
pyfront check app:app
pyfront dev app:app
```

Available starter templates: `minimal`, `multipage`, `dashboard`, `ai`, `advanced`.

## Single-File Quick Example

```python
import pyfront as pf

app = pf.App(title="Counter App")

@app.server
async def save_count(value: int) -> dict[str, int]:
    return {"saved": value}

@app.page("/")
def home():
    count = pf.state(0)
    status = pf.state("")

    async def persist():
        res = await pf.rpc("save_count", count.value)
        status.set(f"Saved {res['saved']}")

    return pf.Page(
        pf.Column(
            pf.Heading("PyFront Counter"),
            pf.Text(lambda: f"Count: {count.value}"),
            pf.Button("Increment", on_click=lambda: count.set(count.value + 1)),
            pf.Button("Save on Server", on_click=persist),
            pf.Text(lambda: status.value),
        )
    )
```

Run with `pyfront dev app:app`. Clicking **Increment** runs 100% in browser Python with zero backend requests; clicking **Save on Server** invokes CPython explicitly over `/_pyfront/rpc`.
