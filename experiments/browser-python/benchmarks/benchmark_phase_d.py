"""Phase D benchmark for integrated PyFront Pyodide Web Worker runtime."""

from __future__ import annotations

import importlib.util
import json
import os
import platform
import socket
import statistics
import sys
import threading
import time
from pathlib import Path
from typing import Any

import httpx
import uvicorn
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[3]
RESULTS_PATH = ROOT / "experiments" / "browser-python" / "results" / "phase_d_results.json"


def _load_app():
    app_path = ROOT / "examples" / "hello-world-py" / "app.py"
    spec = importlib.util.spec_from_file_location("hello_world_py_bench", app_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["hello_world_py_bench"] = mod
    spec.loader.exec_module(mod)
    return mod.app


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return ordered[idx]


class WireTracker:
    def __init__(self, asgi_app: Any) -> None:
        self.app = asgi_app
        self.requests: list[dict[str, Any]] = []

    async def __call__(self, scope: dict, receive: object, send: object) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        path = str(scope.get("path", ""))
        wire = 0
        status = 200

        async def wrapped_send(msg: dict) -> None:
            nonlocal wire, status
            if msg["type"] == "http.response.start":
                status = int(msg.get("status", 200))
            elif msg["type"] == "http.response.body":
                wire += len(msg.get("body", b""))
            await send(msg)  # type: ignore[misc]

        await self.app(scope, receive, wrapped_send)
        if status == 200 and "/favicon.ico" not in path and "/_pyfront/health" not in path:
            self.requests.append({"path": path, "wire_bytes": wire})


def main() -> None:
    app = _load_app()
    tracker = WireTracker(app.asgi_app)
    port = _find_free_port()
    server = uvicorn.Server(uvicorn.Config(tracker, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    base_url = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            if httpx.get(f"{base_url}/_pyfront/health", timeout=0.5).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.05)

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            chromium_version = browser.version
            context = browser.new_context()
            page = context.new_page()
            cdp = context.new_cdp_session(page)
            cdp.send("Performance.enable")

            console_errors: list[str] = []
            page_errors: list[str] = []
            page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: page_errors.append(str(e)))

            # Cold load
            tracker.requests.clear()
            t0 = time.perf_counter()
            page.goto(base_url, wait_until="domcontentloaded")
            shell_visible_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            assert page.locator("#pf-shell-loader").is_visible()

            page.wait_for_function(
                "() => window.__PYFRONT_RUNTIME__?.lifecycle === 'ready'", timeout=60000
            )
            cold_tti_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            page.wait_for_timeout(150)
            cold_requests = list(tracker.requests)
            cold_wire_bytes = sum(r["wire_bytes"] for r in cold_requests)
            cold_timings = page.evaluate("() => window.__PYFRONT_RUNTIME__.timings")

            # Memory after init
            perf_init = {
                m["name"]: float(m["value"])
                for m in cdp.send("Performance.getMetrics").get("metrics", [])
            }
            tel_init = page.evaluate("() => window.__PYFRONT_RUNTIME__.getTelemetry()")

            # 50 local counter clicks (measure DOM patch latency + verify 0 backend requests)
            tracker.requests.clear()
            click_latencies = page.evaluate(
                """async () => {
                    const btn = document.querySelector('[data-testid="inc-btn"]');
                    const ctr = document.querySelector('[data-testid="counter-text"]');
                    const times = [];
                    for (let i = 0; i < 50; i++) {
                        const prev = ctr.textContent;
                        const t0 = performance.now();
                        btn.click();
                        if (ctr.textContent === prev) {
                            await new Promise((resolve) => {
                                const obs = new MutationObserver(() => {
                                    if (ctr.textContent !== prev) {
                                        obs.disconnect();
                                        resolve();
                                    }
                                });
                                obs.observe(ctr, { childList: true, characterData: true, subtree: true });
                            });
                        }
                        times.push(performance.now() - t0);
                    }
                    return times;
                }"""
            )
            assert tracker.requests == []
            assert page.evaluate("() => window.__PYFRONT_RUNTIME__.info.ws_sent_count") == 0

            # Input + server RPC latency
            page.get_by_test_id("name-input").fill("Ada")
            rpc_times: list[float] = []
            for idx in range(1, 6):
                t_rpc = time.perf_counter()
                page.get_by_test_id("ask-server-btn").click()
                page.wait_for_function(
                    f"""() => document.querySelector('[data-testid="server-msg"]')?.textContent
                        ?.includes('(calls={idx})')"""
                )
                rpc_times.append((time.perf_counter() - t_rpc) * 1000.0)

            tel_after = page.evaluate("() => window.__PYFRONT_RUNTIME__.getTelemetry()")
            perf_after = {
                m["name"]: float(m["value"])
                for m in cdp.send("Performance.getMetrics").get("metrics", [])
            }

            # Warm reload
            tracker.requests.clear()
            t1 = time.perf_counter()
            page.reload(wait_until="load")
            page.wait_for_function(
                "() => window.__PYFRONT_RUNTIME__?.lifecycle === 'ready'", timeout=60000
            )
            warm_tti_ms = round((time.perf_counter() - t1) * 1000.0, 2)
            page.wait_for_timeout(150)
            warm_requests = list(tracker.requests)
            warm_wire_bytes = sum(r["wire_bytes"] for r in warm_requests)
            warm_timings = page.evaluate("() => window.__PYFRONT_RUNTIME__.timings")

            assert console_errors == []
            assert page_errors == []
            context.close()
            browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=5)

    out = {
        "environment": {
            "os": platform.platform(),
            "cpu_count": os.cpu_count(),
            "host_python": sys.version.split()[0],
            "chromium_version": chromium_version,
        },
        "cold": {
            "shell_visible_ms": shell_visible_ms,
            "cold_tti_ms": cold_tti_ms,
            "wire_bytes": cold_wire_bytes,
            "wire_kb": round(cold_wire_bytes / 1024.0, 2),
            "requests": cold_requests,
            "worker_timings": cold_timings,
        },
        "warm": {
            "warm_tti_ms": warm_tti_ms,
            "wire_bytes": warm_wire_bytes,
            "wire_kb": round(warm_wire_bytes / 1024.0, 2),
            "requests": warm_requests,
            "worker_timings": warm_timings,
        },
        "interactions": {
            "local_click_median_ms": round(statistics.median(click_latencies), 3),
            "local_click_p95_ms": round(_percentile(click_latencies, 95), 3),
            "local_backend_requests": 0,
            "rpc_round_trip_median_ms": round(statistics.median(rpc_times), 3),
        },
        "memory": {
            "init_js_heap_mb": round(perf_init.get("JSHeapUsedSize", 0.0) / (1024 * 1024), 2),
            "init_wasm_linear_mb": round(float(tel_init["wasmBytes"]) / (1024 * 1024), 2),
            "after_js_heap_mb": round(perf_after.get("JSHeapUsedSize", 0.0) / (1024 * 1024), 2),
            "after_wasm_linear_mb": round(float(tel_after["wasmBytes"]) / (1024 * 1024), 2),
        },
    }
    RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    RESULTS_PATH.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
