# Getting Started with PyFront

## Prerequisites

- Python 3.11 or newer (`3.14` and `3.11` tested).
- Modern desktop browser supporting WebAssembly, Web Workers, and IndexedDB.

## 1. Install PyFront

> **Package Distribution vs. Import Namespace:** PyFront's package-index distribution name is **`pyfront-web`** (`pip install pyfront-web` or `uv pip install pyfront-web`), while the Python import namespace (`import pyfront`) and CLI command (`pyfront`) remain `pyfront`.

```bash
uv pip install pyfront-web
```

## 2. Create and Run Your First App

```bash
pyfront create my-app --template minimal
cd my-app
pyfront dev app:app
```

Open `http://127.0.0.1:8000` in your browser. Available starter templates are `minimal`, `multipage`, `dashboard`, `ai`, and `advanced`.

### What `pyfront dev` Automatically Does

Before starting the ASGI server, `pyfront dev` inspects your project and prepares required runtime assets cleanly:

1. Validates `pyfront.toml` and checks `[server].dependencies` read-only against your active Python environment.
2. Downloads (if not already cached) and SHA-512/SHA-256 verifies pinned **Pyodide `314.0.8`**.
3. Uses static AST analysis on client code to provision **Three.js `0.187.0`** only when required (`[runtime].three = "auto"` by default, or `true` / `false`, or `--with-three`).
4. Resolves `[client].dependencies` against the Pyodide catalog (or configured wheelhouse) and caches verified wheels.

Subsequent runs reuse verified shared caches (`%LOCALAPPDATA%\pyfront\` on Windows, `${XDG_CACHE_HOME:-~/.cache}/pyfront/` on Linux/macOS) without hitting the network.

## 3. Explicit Preparation (`pyfront setup`)

To download and verify assets explicitly without starting the dev server:

```bash
pyfront setup --yes
pyfront setup --with-three
pyfront setup --all --project
pyfront setup --json
```

Use `--project` to store runtime and package caches under `./.pyfront/` instead of the shared per-user cache.

## 4. Separating Dependency Classes

- **Host Python dependencies (`[server].dependencies` / `pyproject.toml`):** Managed manually with `uv` or `pip` (e.g. `uv sync`). PyFront reports missing or incompatible packages and never mutates your host environment.
- **Pyodide runtime (`314.0.8`):** Provisioned and integrity-checked automatically by PyFront.
- **Browser Python dependencies (`[client].dependencies`):** Must come from the Pyodide `314.0.8` catalog or pure-Python wheels in a local wheelhouse. Arbitrary C-extension packages from PyPI cannot be installed automatically into WebAssembly.
- **Three.js (`0.187.0`, optional):** Provisioned on demand when 3D graphics are used or explicitly enabled.
- **Development tools (`playwright`, `pytest`, `ruff`, `pyright`):** Optional dev tools excluded from runtime provisioning.

## 5. Single-File Quick Example

```python
import pyfront as pf

app = pf.App(title="Counter App")


@app.server
async def save_count(value: int) -> dict[str, int]:
    return {"saved": value}


@app.page("/")
def home():
    count = pf.state(0)
    saved = pf.state("")

    async def persist():
        res = await pf.rpc("save_count", count.value)
        saved.set(f"Saved {res['saved']}")

    return pf.Page(
        pf.Column(
            pf.Heading("PyFront Counter"),
            pf.Text(lambda: f"Count: {count.value}"),
            pf.Button("Increment", on_click=lambda: count.set(count.value + 1)),
            pf.Button("Save on Server", on_click=persist),
            pf.Text(lambda: saved.value),
        )
    )
```

## 6. Troubleshooting First-Run Provisioning

- **Corrupt or interrupted runtime cache:** Run `pyfront setup --force` to atomically re-download and re-verify SHA-256 hashes (existing valid caches are preserved if replacement fails).
- **Missing server packages:** Run `uv sync` or `python -m pip install -e .` and re-check with `pyfront doctor`.
- **Stale `pyfront.lock.json`:** PyFront refuses to silently overwrite an out-of-date lockfile; run `pyfront deps lock` explicitly to refresh it.
