# PyFront Authoring Model

PyFront gives Python developers two cohesive authoring modes backed by the same two-target execution contract:

1. **Single-file Python authoring** (`@app.page` + `@pf.client` + `@app.server` + `@app.upload`) for cohesive applications.
2. **Modular multi-file applications** (`client_file="client/main.py"` + shared components/routes) for larger projects.

## Single-File Execution Extraction (`browser_runtime/single_file.py`)

When an `App` defines `@app.page(...)` routes without `client_file`:

- `extract_single_file_client_bundle(app)` parses the defining module's AST.
- `@app.page(...)` route handlers and `@pf.client` functions/classes are extracted into the client Python bundle (`user_client.py`).
- Top-level imports referencing `pyfront`, safe standard-library modules, or locked client packages in `pyfront.toml` are preserved.
- `@app.server` and `@app.upload` functions, server-only imports (`sqlite3`, `os`, database drivers, etc.), and unmarked top-level server constants/secrets remain strictly on CPython and are never serialized into `/_pyfront/client/bundle.json`.
- If client code directly calls an `@app.server` function instead of `await pf.rpc(...)` or `pf.rpc_stream(...)`, bundle validation rejects startup with an explicit error.

## Modular Project Layout (`pyfront create <name> --template ...`)

Scaffolding templates (`minimal`, `multipage`, `dashboard`, `ai`, `advanced`) generate:

```text
my-app/
├── pyproject.toml
├── pyfront.toml
├── app.py          # App config, @app.server RPCs, ASGI target
├── client/
│   └── main.py     # Browser-executed PyFront UI & state
├── assets/
├── README.md
└── .gitignore
```

Both modes share the same browser Worker execution engine (Pyodide 314.0.8) and CPython/Starlette server boundary.
