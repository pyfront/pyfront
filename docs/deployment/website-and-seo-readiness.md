# Package Deployment, Static Content & Website Readiness

## 1. Packaging & Hosting a PyFront Application

A deployed PyFront server requires:
1. Installing the `pyfront` wheel (or project dependencies) in a Python `>=3.11` environment.
2. Self-hosted Pyodide `314.0.8` assets (and Three.js `0.187.0` if 3D views are used), fetched once via `pyfront runtime fetch` / `pyfront runtime fetch --three` into cache or `--project` (`.pyfront/runtime/...`) with zero runtime CDN dependency.
3. Optional locked client wheels cached via `pyfront deps lock` + `pyfront deps fetch` ([Offline Applications Guide](../guides/offline-applications.md)).
4. Placing static textures or `.glb`/`.gltf` files under the application's `assets/` folder (or passing `App(..., assets_dir=...)`).

Run in production using Uvicorn/ASGI:

```bash
uvicorn app:app.asgi_app --host 0.0.0.0 --port 8000
```

*(Note: For TLS, reverse proxy behind Caddy, Nginx, or a cloud load balancer forwarding WebSocket upgrades for `/_pyfront/rpc` and preserving `Origin` headers.)*

---

## 2. SSR / SSG & SEO Readiness Inspection (for the Future PyFront Website)

Code inspection of [packages/python/pyfront/browser_runtime/server.py](../../packages/python/pyfront/browser_runtime/server.py) and [packages/python/pyfront/server/asgi.py](../../packages/python/pyfront/server/asgi.py):

| Capability | Current Status (`0.1.0a0`) | Evidence Observed in Source |
|---|---|---|
| **Full Component HTML SSR** | **Not Implemented** | `page_shell` returns `_render_pyodide_shell(...)`, which outputs `<div id="pf-root">` with a loading shell until Pyodide hydrates in the browser Worker. |
| **Static Site Export / Pre-Rendering (SSG)** | **Not Implemented** | No `pyfront export` / pre-render CLI command exists. |
| **Meta Tags, Canonical URLs, `sitemap.xml`, `robots.txt`** | **Not Implemented** | Only `<title>`, runtime `<meta>` tags, and SPA routes exist in `_render_pyodide_shell`. |
| **Accessible Server-Rendered Docs** | **Not Implemented natively** | Requires static HTML generation before Pyodide loads to serve search crawlers cleanly. |

## 3. Recommended Strategy for the Official PyFront Website

Because Pyodide cold Wasm initialization measures ~`4.9–5.8 s` on first visit and search crawlers / landing visitors expect instant SEO-readable HTML:

1. **Interim Static Landing + Documentation Shell:** Serve pre-generated static HTML landing pages, OpenGraph/canonical `<meta>` tags, `sitemap.xml`, and `robots.txt` for marketing and documentation routes (`/` and `/docs/**`) so documentation renders in `<100 ms` with full accessibility and crawlability without booting WebAssembly.
2. **PyFront-Powered Interactive Playgrounds:** Embed PyFront apps on `/playground` and interactive 2D/3D example routes (or lazy-hydrate live examples on demand via the published `pyfront` alpha package) so PyFront powers the interactive demos cleanly while keeping documentation fast.
3. **Verdict on Official Website Readiness:** The published `pyfront` alpha package **can** already host interactive demos cleanly via ASGI, while static documentation/SEO pages should use a lightweight static HTML shell until PyFront adds first-class SSR/SSG pre-rendering in a later milestone.
