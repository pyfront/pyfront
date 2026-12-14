# PyFront Alpha (`0.1.0a0`) Security Audit

**Audit Scope:** Static inspection of PyFront server, WebSocket RPC, session management, static/asset serving, AST client/server execution boundary, SVG sanitizer, 3D texture/GLTF validation, and archive packaging in `the repository root`.\
**Not Performed Locally:** External online advisory database queries (`pip-audit`, `npm audit` against `registry.npmjs.org` per local-only no-API policy) and external third-party penetration testing.

---

## 1. Security Controls Verified in Source Code

| Surface | Control Implemented | Source Location | Severity If Misconfigured |
|---|---|---|---|
| **HTTP Security Headers & CSP** | `_PYODIDE_SECURITY_HEADERS` sets `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`, and strict CSP (`default-src 'self'`, `script-src 'self' 'wasm-unsafe-eval'`, `worker-src 'self'`, `connect-src 'self' ws: wss:`, `object-src 'none'`, `base-uri 'self'`) | [server.py](../../packages/python/pyfront/browser_runtime/server.py#L88-L101) | Medium |
| **HTML Shell Rendering** | `_render_pyodide_shell` escapes `title`, `loading_title`, and `loading_message` with `html.escape(..., quote=True)` and constrains `theme` to `"dark" | "light"` | [server.py](../../packages/python/pyfront/browser_runtime/server.py#L119-L131) | High |
| **Session Isolation & Token Check** | `InMemorySessionStore` issues cryptographically random session tokens; `Session.verify_token` compares via `hmac.compare_digest` | [session.py](../../packages/python/pyfront/server/session.py#L49-L53) | High |
| **WebSocket RPC Origin & Session Auth** | `rpc_ws` enforces `_is_origin_allowed(origin, host, app_config.allowed_origins)` and validates `session_id` + `session_token` before accepting commands; enforces `max_ws_bytes` (`1_048_576` default) and `validate_rpc_client_envelope` | [server.py](../../packages/python/pyfront/browser_runtime/server.py#L467-L601) | High |
| **Production Exception Redaction** | When `app_config.debug` is `False` (default), `rpc_ws` catches backend exceptions and returns generic `"Server RPC execution failed."` instead of tracebacks or internal file paths | [server.py](../../packages/python/pyfront/browser_runtime/server.py#L549-L561) | Medium |
| **File Upload Limits & Path Stripping** | `upload_file` checks `Origin` (when present), validates session token, rejects `Content-Length` and streamed body bytes above `max_upload_bytes` (`10_485_760` default) with HTTP `413`, and strips path components via `Path(unquote(raw_name)).name` | [server.py](../../packages/python/pyfront/browser_runtime/server.py#L636-L680) | High |
| **Static Asset Path Traversal & Allowlist** | `serve_pyodide`, `serve_three`, `serve_package`, and `serve_project_asset` resolve targets and verify `target.is_relative_to(...)`; `serve_project_asset` also blocks dotfiles (`.*`) and enforces `_ALLOWED_PROJECT_ASSET_EXTS` with `X-Content-Type-Options: nosniff` (`.py`/`.key`/`.pem` return `403`) | [server.py](../../packages/python/pyfront/browser_runtime/server.py#L273-L407), [server.py](../../packages/python/pyfront/browser_runtime/server.py#L738-L758) | High |
| **Client/Server AST Boundary Guard** | `boundary.py` rejects `DEFAULT_FORBIDDEN_MODULES`, server imports (`pyfront.server`, `pyfront.cli`, `pyfront.App`), `os.environ`/`os.getenv`, `@app.server` inside client modules, undeclared third-party imports, and directory traversal | [boundary.py](../../packages/python/pyfront/browser_runtime/boundary.py#L101-L320) | Architectural Guard |
| **Untrusted SVG Sanitizer** | `svg_io.py` enforces byte and node caps, rejects `<!DOCTYPE`/`<!ENTITY`, unsafe PIs (`<?xml-stylesheet`), `<script>`, `<foreignObject>`, inline `on*` handlers, `javascript:`/`vbscript:`/`https?:`/`//` URLs, and unsafe CSS expressions | [svg_io.py](../../packages/python/pyfront/browser_runtime/client/svg_io.py#L14-L50) | High |
| **3D Asset URI Restrictions & Tarball Hardening** | Texture/3D loaders reject remote `http://`/`https://`/`javascript:`/`file://`/`..` paths; `assets.py` verifies SHA-512 (Three.js tarball) and per-file SHA-256 checksums (`PYODIDE_FILE_SHA256`, `THREE_FILE_SHA256`, wheel lock hashes) and guards archive extraction against path traversal | [assets.py](../../packages/python/pyfront/browser_runtime/assets.py), [test_security_hardening.py](../../tests/pyodide_runtime/test_security_hardening.py) | High |

---

## 2. Findings & Risk Ratings

| Severity | Finding | Current Mitigation / Recommended Guidance |
|---|---|---|
| **Informational (By Design)** | **Browser-executed client Python source (`/_pyfront/client/bundle.json`) is visible to the end user's browser.** Any code in `client.py`, `client/`, or `@app.page(...)` functions is downloaded to the Pyodide Web Worker. | Documented prominently in `README.md`, `SECURITY.md`, and `docs/architecture/client-server-execution-model.md`. Secrets, database drivers, auth checks, and proprietary logic **must** live inside `@app.server` or server-only modules. AST boundary checking is a developer safety rail, not cryptographic obfuscation. |
| **Low** | **`_is_origin_allowed` allows requests with empty `Origin` header** (`if not origin: return True`) when `allowed_origins is None` so non-browser ASGI test clients can exercise WebSocket routes without synthesizing `Origin`. | Web browsers always attach `Origin` on WebSocket upgrades and cross-origin `POST` requests, enforcing exact `host` matching. Production deployments with known domains should explicitly configure `allowed_origins=["https://app.example.com"]` on `App(...)`. |
| **Low / Operational** | **Pyodide `script-src` requires `'wasm-unsafe-eval'` in CSP.** WebAssembly compilation in Chromium/Firefox requires `'wasm-unsafe-eval'` alongside `'self'`. `'unsafe-eval'` (arbitrary JS `eval`) is **not** enabled. | Standard WebAssembly CSP posture; inline styles remain scoped via `'unsafe-inline'` for theme token variables. |
| **Low / Operational** | **Default `InMemorySessionStore` is single-process only.** Multi-worker production Uvicorn (`--workers > 1`) without sticky sessions or a custom `SessionStore` cannot share in-memory session tokens across processes. | `SessionStore` protocol exists (`session.py#L61-L79`); single-worker process or reverse-proxy sticky routing should be used until an external store adapter (e.g., Redis) is implemented. |
| **Not Run (Blocked by Offline Rule)** | Live CVE lookup (`pip-audit` on Python deps; `npm audit` against `registry.npmjs.org` for legacy `@pyfront/runtime` dev deps) requires outbound network queries. | Pinned `uv.lock`, minimal runtime dependencies (`starlette>=1.10.0,<2.0`, `uvicorn[standard]>=0.56.0,<1.0`), verified Pyodide/Three.js SHA-512/SHA-256 digests. Run `pip-audit` / `npm audit` in an authorized networked environment before production deployment. |

---

## 3. Clean-State Verification Verdict

No **Critical**, **High**, or unresolved **Medium** code-level vulnerabilities were found within inspected PyFront server, session, sanitizer, or asset-verification paths. Release of `0.1.0a0` is acceptable as an alpha framework provided documentation continues to state clearly that client Python bundles are public browser code and production apps must configure explicit `allowed_origins` and run `debug=False`.

---

## 4. J0 Live Dependency Vulnerability Audit (`2026-12-14`, Commit `5fb58ed`)

Live online vulnerability scans were executed without upgrading or modifying `uv.lock` or `package-lock.json`:

1. **Python Runtime Dependencies (`uvx pip-audit`, 13 packages across Windows & POSIX markers stripped):**
   - Audited: `anyio==4.16.0`, `click==8.5.1`, `h11==0.16.0`, `httptools==0.9.0`, `idna==3.22`, `python-dotenv==1.2.4`, `pyyaml==6.0.4`, `starlette==1.10.0`, `typing-extensions==4.16.0`, `uvicorn==0.56.0`, `uvloop==0.24.0`, `watchfiles==1.3.0`, `websockets==17.4`.
   - Result: **0 known vulnerabilities** (`vulnerable=0`, exit `0`).
2. **Python All Dependency Groups (`uvx pip-audit`, 27 packages: runtime + `dev`):**
   - Additionally audited dev-only packages: `certifi==2026.11.20`, `colorama==0.4.6`, `greenlet==3.5.6`, `httpcore==1.0.9`, `httpx==0.29.0`, `iniconfig==2.3.1`, `nodeenv==1.12.0`, `packaging==26.4`, `playwright==1.66.0`, `pluggy==1.7.0`, `pygments==2.21.0`, `pyright==1.1.414`, `pytest==9.2.0`, `ruff==0.17.7`.
   - Result: **0 known vulnerabilities** (`vulnerable=0`, exit `0`).
3. **Legacy Frontend JavaScript (`npm --prefix packages/frontend audit`):**
   - Audited `128` lockfile entries (`prod: 5` including archived `solid-js@1.9.20`; `dev: 124` including `vite@8.4.2`, `vitest@5.1.2`, `typescript@5.9.3`, `vite-plugin-solid@2.11.17`, `happy-dom@21.0.4`).
   - Result: **`found 0 vulnerabilities`** (`info: 0, low: 0, moderate: 0, high: 0, critical: 0`, exit `0`).
