# PyFront Testing & Benchmark Strategy

## 1. Multi-Layer Testing Strategy

PyFront enforces verification at every layer rather than relying on import checks or HTTP 200 responses.

| Layer | Tooling | Scope & Assertions | Phase Introduced |
|---|---|---|---|
| **Python Unit Tests** | `pytest` | `Element` serialization, deterministic IDs, `Signal`/`Expr` AST construction, `ClientAction` serialization, error messages, theme tokens. | Phase 1 |
| **Protocol & Security Tests** | `pytest` | Envelope version validation (`v: 1`), `Origin` rejection on WS, invalid/missing `session_token` rejection, unauthorized handler ID rejection, oversized payload rejection, XSS payload escaping, safe inline CSS validation. | Phase 1 |
| **ASGI & Session Isolation Tests** | `pytest` + Starlette `TestClient` / `httpx` | Two concurrent sessions mutating separate `Session` state without cross-talk; sync callback offloading does not block concurrent `/health` or WS ping; session TTL expiry. | Phase 1 |
| **TypeScript / Frontend Unit Tests** | `vitest` | Safe AST evaluator (arithmetic, boolean, `concat`, unknown op rejection), patch applier (`set_signal`, `set_text`, `set_prop`, `replace_node`, `insert_child`, `remove_child`), WS reconnect backoff. | Phase 1 |
| **Static Analysis** | `ruff`, `pyright`, `tsc --noEmit` | Zero lint errors, strict type safety across Python & TypeScript boundaries. | Phase 1 |
| **Real Browser E2E & A11y Tests** | `playwright` (Chromium) | Boot real ASGI server -> load page -> verify DOM rendering -> click local counter & verify **zero WS frames sent** -> trigger server callback & verify DOM updates -> toggle theme -> keyboard Tab/Enter navigation -> assert **zero console errors / uncaught pageerrors**. | Phase 1 |

### Playwright Browser Binary Installation (Separate Step)
Installing the `playwright` Python dev dependency via `uv sync --dev` does **not** download browser binaries. Before running `tests/e2e/` for the first time on a machine, install the Chromium browser binary explicitly:

```bash
uv run playwright install chromium
```

### Phase D Test Suites
- `tests/python/` & `tests/e2e/`: Legacy SolidJS + Starlette baseline (retained until Phase E retirement).
- `tests/pyodide_runtime/` & `tests/e2e_pyodide/`: Execution boundary AST tests, pure-Python reactive/VDOM patch tests, Pyodide ASGI/RPC security & session isolation tests, and real Chromium E2E tests (`examples/hello-world-py/app.py`).
- Run all suites together: `uv run pytest -v` (plus `npm test` inside `packages/frontend` for legacy TS tests).

---

## 2. Initial Bundle Size Budget Policy

- **No invented numbers prior to Phase 1 build.**
- Immediately after building the first working Phase 1 SolidJS + Vite runtime bundle, measure and record:
  - Raw JS size (bytes) and gzip/brotli JS size (bytes)
  - Raw CSS size (bytes) and gzip/brotli CSS size (bytes)
- Target budget for Phase 1 core runtime: **<= 35 kB gzipped JS** and **<= 10 kB gzipped CSS** (to be verified and adjusted based on measured Phase 1 output).
- Optional modules (Three.js 3D, charts, code editor) are strictly excluded from the initial bundle and verified via Vite chunk analysis (`rollupOptions` / asset manifest check).

---

## 3. Comparative Benchmark Suite (`benchmarks/`)

Planned across Phases 2–5 to fulfill Part 7.3 with **100% reproducible scripts, fixed hardware/browser specs, and honest reporting** (reporting regressions as well as wins).

### Comparison Targets
- **PyFront** (current measured build)
- **Reflex** (pinned version)
- **NiceGUI** (pinned version)
- **Streamlit** (for dashboard/AI chat workloads)
- **Vanilla SolidJS / React SPA** (baseline ceiling reference)
- **Vanilla Three.js** (baseline ceiling for 3D workload)

### Scenarios (Part 7.3)
1. **Initial Page Load:** Hello/dashboard page cold & warm load.
2. **Basic Component Interactions:** 100 rapid toggles/counter clicks (local vs server-round-trip latency).
3. **Large Component Tree:** 2,000 mounted UI nodes initial render & single-leaf update.
4. **Form-Heavy App:** 100 controlled/validated inputs.
5. **Large Data Table:** 10,000 records with scroll, filter, and sort.
6. **Realtime Chart Updates:** 20 Hz streaming telemetry updates.
7. **Streaming AI Chat:** Token-by-token simulated LLM streaming response.
8. **Multi-Route Navigation:** Switching across 10 routes with nested layouts.
9. **3D Scene:** 1,000 animated meshes + orbit controls + raycast selection.
10. **Concurrent Users:** 100 simulated concurrent WebSocket/HTTP users.

### Recorded Metrics
- **Web Vitals & Browser:** TTFB, FCP, LCP, Interaction Latency (p50/p95/p99), Long Tasks (> 50 ms), JS/CSS bundle size (raw & gzip), Browser JS Heap MB, Animation/3D FPS & frame time (ms).
- **Network & Server:** HTTP bytes, WebSocket frames & bytes per interaction, Server CPU %, Server RSS MB, Request/Event throughput (ops/sec).
- **Environment Metadata:** OS, CPU model/cores, RAM, Python version, Chromium version, exact package versions, and CLI command to reproduce.
