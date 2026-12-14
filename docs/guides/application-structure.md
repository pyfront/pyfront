# Application Structure & Client/Server Boundaries

PyFront enforces a strict separation between **browser-executed Python** (Pyodide Web Worker) and **server-executed Python** (CPython ASGI):

| Responsibility | Target | Marker / Module |
|---|---|---|
| UI tree, signals, forms, routing | Browser | `@app.page`, `@pf.client`, `client/main.py` |
| DB queries, secrets, AI inference, files | Server | `@app.server`, `@app.upload`, `app.py` |

## Option A: Single-File Application (`@app.page` + `@pf.client`)

Keep small and medium apps in `app.py`. Decorate UI helpers with `@pf.client`, routes with `@app.page(...)`, and backend procedures with `@app.server`. Server imports (such as `sqlite3` or database SDKs) and top-level server secrets are omitted from the extracted browser bundle automatically.

## Option B: Modular Multi-File Application (`client_file="client/main.py"`)

For larger codebases, keep `app.py` as the backend entrypoint:

```python
app = pf.App(
    title="Workspace App",
    client_file=Path(__file__).parent / "client" / "main.py",
)
```

PyFront recursively resolves relative/local client imports under `client/` and validates that no server-only packages or unmarked secrets cross into the browser bundle.

## Checking Boundaries Before Deploying

```bash
pyfront check app:app
pyfront doctor --target app:app
```
