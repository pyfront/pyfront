# Security Policy

## Supported Versions (`Alpha`)

PyFront is currently in pre-1.0 **alpha (`0.1.0a0`)**. Security fixes target the latest alpha release on `main`.

## Security Architecture Summary

- **Client vs. Server Isolation:** Browser bundles are filtered statically via AST boundary validation (`collect_client_bundle` / `extract_single_file_client_bundle`) and served separately from backend handlers, though **treat client bundles as public browser code** and keep secrets/private logic strictly inside `@app.server` handlers or unreferenced server modules.
- **Strict Content Security Policy (CSP):** Default headers enforce `script-src 'self' 'wasm-unsafe-eval'`, `worker-src 'self'`, `object-src 'none'`, `base-uri 'self'`, and `X-Content-Type-Options: nosniff`.
- **Safe Asset & SVG Handling:** Static project assets under `/assets/` enforce canonical path containment (`is_relative_to`), extension allowlists, and dotfile/`..` blocking; SVG parsing blocks `<!DOCTYPE`, `<!ENTITY`, `javascript:` URIs, `<script>`, and `on*` attributes; WebSockets validate `Origin` headers, payload sizes (`max_ws_bytes`), and opaque callback IDs.
- **Verified Runtimes:** Pyodide `314.0.8` and Three.js `0.187.0` tarballs and extracted files are checked against pinned SHA-512 and SHA-256 digests (`pyfront runtime verify --three`).

## Reporting a Vulnerability

**Please do not report security vulnerabilities through public GitHub issues.**

1. Once `https://github.com/pyfront/pyfront` is populated and **GitHub Private Vulnerability Reporting** is confirmed enabled by the repository owner (**Security -> Advisories -> Report a vulnerability**), use that private advisory workflow. (It is not yet verified active while the remote repository is unpushed.)
2. Include reproduction steps, affected PyFront version (`pyfront info`), component (`server`, `ws`, `client_bundle`, `assets3d`, `deps`), and proof-of-concept details.
3. Maintainers aim to acknowledge private reports promptly, avoid public disclosure of unpatched details, secrets, or session tokens, and publish verified fixes in [CHANGELOG.md](CHANGELOG.md).
