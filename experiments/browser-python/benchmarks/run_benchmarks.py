"""Reproducible Chromium CDP benchmark & functional verification for Phase B prototypes."""

from __future__ import annotations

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
from playwright.sync_api import Page, sync_playwright

EXP_ROOT = Path(__file__).resolve().parents[1]
RESULTS_PATH = EXP_ROOT / "results" / "benchmark_results.json"

if str(EXP_ROOT / "shared-demo") not in sys.path:
    sys.path.insert(0, str(EXP_ROOT / "shared-demo"))

from server import app as demo_app  # noqa: E402


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _classify_url(url: str) -> str:
    lower = url.split("?", 1)[0].lower()
    if lower.endswith(".wasm"):
        return "wasm"
    if lower.endswith("python_stdlib.zip"):
        return "stdlib"
    if lower.endswith(".py"):
        return "app_py"
    if lower.endswith(".css"):
        return "css"
    if lower.endswith(".js") or lower.endswith(".mjs"):
        return "js"
    if lower.endswith(".json"):
        return "metadata_json"
    if lower.endswith("/main") or lower.endswith("/worker") or lower.endswith("/transcrypt/"):
        return "html"
    return "other"


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return ordered[idx]


def _summarize_wire_log(entries: list[dict[str, Any]]) -> dict[str, Any]:
    by_cat: dict[str, dict[str, int]] = {}
    total_wire = 0
    for rec in entries:
        path = str(rec["path"])
        if "/favicon.ico" in path:
            continue
        cat = _classify_url(path)
        if cat not in by_cat:
            by_cat[cat] = {"wire_bytes": 0, "files": 0}
        wb = int(rec["wire_bytes"])
        by_cat[cat]["wire_bytes"] += wb
        by_cat[cat]["files"] += 1
        total_wire += wb
    return {
        "total_wire_bytes": total_wire,
        "total_wire_kb": round(total_wire / 1024.0, 2),
        "total_wire_mb": round(total_wire / (1024.0 * 1024.0), 3),
        "total_requests": len([e for e in entries if "/favicon.ico" not in str(e["path"])]),
        "by_category": by_cat,
        "files": [
            {
                "path": e["path"],
                "category": _classify_url(str(e["path"])),
                "wire_bytes": e["wire_bytes"],
                "encoding": e["encoding"],
            }
            for e in entries
            if "/favicon.ico" not in str(e["path"])
        ],
    }


def _read_cdp_heap(cdp: Any, page: Page) -> dict[str, float]:
    metrics_resp = cdp.send("Performance.getMetrics")
    by_name = {m["name"]: float(m["value"]) for m in metrics_resp.get("metrics", [])}
    wasm_bytes = page.evaluate(
        "async () => typeof window.__GET_WASM_BYTES__ === 'function' ? await window.__GET_WASM_BYTES__() : 0"
    )
    js_used_mb = round(by_name.get("JSHeapUsedSize", 0.0) / (1024 * 1024), 2)
    js_total_mb = round(by_name.get("JSHeapTotalSize", 0.0) / (1024 * 1024), 2)
    wasm_mb = round(float(wasm_bytes) / (1024 * 1024), 2)
    return {
        "js_heap_used_mb": js_used_mb,
        "js_heap_total_mb": js_total_mb,
        "wasm_linear_mb": wasm_mb,
        "combined_used_mb": round(js_used_mb + wasm_mb, 2),
    }


def _collect_network_profile(page: Page, cdp: Any) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    req_urls: dict[str, str] = {}
    records: list[dict[str, Any]] = []
    cached_flags: dict[str, bool] = {}

    def on_req(params: dict[str, Any]) -> None:
        req_urls[params["requestId"]] = str(params["request"]["url"])

    def on_resp(params: dict[str, Any]) -> None:
        resp = params.get("response", {})
        cached_flags[params["requestId"]] = bool(
            resp.get("fromDiskCache") or resp.get("fromMemoryCache") or resp.get("fromPrefetchCache")
        )

    def on_done(params: dict[str, Any]) -> None:
        rid = params["requestId"]
        url = req_urls.get(rid, "")
        if not url or "/api/" in url or "/favicon.ico" in url:
            return
        records.append(
            {
                "url": url,
                "category": _classify_url(url),
                "encoded_bytes": int(params.get("encodedDataLength", 0)),
                "from_cache": cached_flags.get(rid, False),
            }
        )

    cdp.on("Network.requestWillBeSent", on_req)
    cdp.on("Network.responseReceived", on_resp)
    cdp.on("Network.loadingFinished", on_done)

    summary: dict[str, dict[str, Any]] = {}
    return summary, records


def _summarize_records(records: list[dict[str, Any]]) -> dict[str, Any]:
    by_cat: dict[str, dict[str, int]] = {}
    total_wire = 0
    cached_count = 0
    for rec in records:
        cat = rec["category"]
        if cat not in by_cat:
            by_cat[cat] = {"wire_bytes": 0, "files": 0}
        by_cat[cat]["wire_bytes"] += int(rec["encoded_bytes"])
        by_cat[cat]["files"] += 1
        total_wire += int(rec["encoded_bytes"])
        if rec["from_cache"]:
            cached_count += 1
    return {
        "total_wire_bytes": total_wire,
        "total_wire_kb": round(total_wire / 1024.0, 2),
        "total_wire_mb": round(total_wire / (1024.0 * 1024.0), 3),
        "cached_responses": cached_count,
        "total_requests": len(records),
        "by_category": by_cat,
    }


def _verify_12_features(page: Page, base_url: str, target_name: str) -> None:
    api_requests: list[str] = []
    page.on("request", lambda req: api_requests.append(req.url) if "/api/" in req.url else None)

    assert page.locator("#counter-text").inner_text() == "Count: 0"
    assert page.locator("#derived-text").inner_text() == "Double: 0"
    assert page.locator("#error-text").inner_text() == "Name is required."
    assert not page.locator("#cond-badge").is_visible()

    # Local counter + derived + conditional + localStorage
    page.click("#btn-inc")
    page.wait_for_function("() => document.getElementById('counter-text')?.textContent === 'Count: 1'")
    page.click("#btn-inc")
    page.wait_for_function("() => document.getElementById('counter-text')?.textContent === 'Count: 2'")
    page.click("#btn-inc")
    page.wait_for_function("() => document.getElementById('counter-text')?.textContent === 'Count: 3'")
    assert page.locator("#derived-text").inner_text() == "Double: 6"
    assert page.locator("#cond-badge").is_visible()
    assert page.evaluate("() => localStorage.getItem('pf_proto_count')") == "3"

    page.click("#btn-dec")
    page.wait_for_function("() => document.getElementById('counter-text')?.textContent === 'Count: 2'")
    assert not page.locator("#cond-badge").is_visible()

    page.click("#btn-reset")
    page.wait_for_function("() => document.getElementById('counter-text')?.textContent === 'Count: 0'")

    # Form validation & input binding
    page.fill("#name-input", "Al")
    page.wait_for_function(
        "() => document.getElementById('error-text')?.textContent === 'Name must be at least 3 characters.'"
    )
    page.fill("#name-input", "Ada")
    page.wait_for_function("() => document.getElementById('error-text')?.textContent === ''")
    assert page.locator("#preview-text").inner_text() == "Preview: Ada"

    # Theme toggle
    assert page.evaluate("() => document.documentElement.getAttribute('data-theme')") == "light"
    page.click("#btn-theme")
    page.wait_for_function(
        "() => document.documentElement.getAttribute('data-theme') === 'dark'"
    )
    page.click("#btn-theme")
    page.wait_for_function(
        "() => document.documentElement.getAttribute('data-theme') === 'light'"
    )

    assert api_requests == [], f"{target_name}: local actions triggered backend requests: {api_requests}"

    # Server callback (explicit backend Python call)
    page.click("#btn-inc")
    page.wait_for_function("() => document.getElementById('counter-text')?.textContent === 'Count: 1'")
    page.click("#btn-server")
    page.wait_for_function(
        "() => document.getElementById('server-msg')?.textContent?.includes('Backend CPython greeted Ada (count=1, calls=1)')"
    )
    assert len(api_requests) == 1


def _measure_latencies(page: Page) -> dict[str, Any]:
    # 50 counter click-to-DOM latencies
    click_latencies = page.evaluate(
        """async () => {
            const btn = document.getElementById('btn-inc');
            const counter = document.getElementById('counter-text');
            const times = [];
            for (let i = 0; i < 50; i++) {
                const prev = counter.textContent;
                const t0 = performance.now();
                btn.click();
                if (counter.textContent === prev) {
                    await new Promise((resolve) => {
                        const obs = new MutationObserver(() => {
                            if (counter.textContent !== prev) {
                                obs.disconnect();
                                resolve();
                            }
                        });
                        obs.observe(counter, { childList: true, characterData: true, subtree: true });
                    });
                }
                times.push(performance.now() - t0);
            }
            return times;
        }"""
    )

    # 20 input validation latencies
    val_latencies = page.evaluate(
        """async () => {
            const inp = document.getElementById('name-input');
            const err = document.getElementById('error-text');
            const times = [];
            for (let i = 0; i < 20; i++) {
                const val = i % 2 === 0 ? 'Al' : 'Ada';
                const target = i % 2 === 0 ? 'Name must be at least 3 characters.' : '';
                const t0 = performance.now();
                inp.value = val;
                inp.dispatchEvent(new Event('input', { bubbles: true }));
                if (err.textContent !== target) {
                    await new Promise((resolve) => {
                        const obs = new MutationObserver(() => {
                            if (err.textContent === target) {
                                obs.disconnect();
                                resolve();
                            }
                        });
                        obs.observe(err, { childList: true, characterData: true, subtree: true });
                    });
                }
                times.push(performance.now() - t0);
            }
            return times;
        }"""
    )

    # 5 server round-trips
    server_latencies: list[float] = []
    for _ in range(5):
        prev_txt = page.locator("#server-msg").inner_text()
        t0 = time.perf_counter()
        page.click("#btn-server")
        page.wait_for_function(
            "(prev) => document.getElementById('server-msg')?.textContent !== prev",
            arg=prev_txt,
        )
        server_latencies.append((time.perf_counter() - t0) * 1000.0)

    return {
        "click_median_ms": round(statistics.median(click_latencies), 3),
        "click_p95_ms": round(_percentile(click_latencies, 95), 3),
        "click_mean_ms": round(statistics.mean(click_latencies), 3),
        "validation_median_ms": round(statistics.median(val_latencies), 3),
        "validation_p95_ms": round(_percentile(val_latencies, 95), 3),
        "server_rt_median_ms": round(statistics.median(server_latencies), 3),
    }


def _measure_heavy_responsiveness(page: Page) -> dict[str, Any]:
    return page.evaluate(
        """async () => {
            const heavyEl = document.getElementById('heavy-text');
            const btn = document.getElementById('btn-heavy');
            const deltas = [];
            let last = performance.now();
            let running = true;

            function tick(now) {
                deltas.push(now - last);
                last = now;
                if (running) requestAnimationFrame(tick);
            }
            requestAnimationFrame(tick);

            // Let 3 baseline frames run
            await new Promise((r) => setTimeout(r, 60));
            const t0 = performance.now();
            if (typeof window.__WAIT_HEAVY_DONE__ === 'function') {
                await window.__WAIT_HEAVY_DONE__();
            } else {
                btn.click();
            }
            const wallMs = performance.now() - t0;
            await new Promise((r) => setTimeout(r, 60));
            running = false;

            const maxDelta = deltas.length ? Math.max(...deltas) : 0;
            return {
                compute_wall_ms: Math.round(wallMs * 100) / 100,
                heavy_output: heavyEl.textContent,
                frames_rendered: deltas.length,
                max_raf_delta_ms: Math.round(maxDelta * 100) / 100,
            };
        }"""
    )


def benchmark_target(browser: Any, base_url: str, name: str, route: str) -> dict[str, Any]:
    url = f"{base_url}{route}"
    context = browser.new_context()
    page = context.new_page()
    cdp = context.new_cdp_session(page)
    cdp.send("Network.enable")
    cdp.send("Performance.enable")

    console_errors: list[str] = []
    page_errors: list[str] = []
    page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: page_errors.append(str(e)))

    httpx.post(f"{base_url}/_bench/reset", timeout=2.0)

    t0 = time.perf_counter()
    page.goto(url, wait_until="load")
    page.wait_for_function("() => window.__PROTO_READY__ === true", timeout=60000)
    cold_wall_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    page.wait_for_timeout(150)

    wire_entries = httpx.get(f"{base_url}/_bench/net", timeout=2.0).json()["requests"]
    cold_network = _summarize_wire_log(wire_entries)
    cold_timings = page.evaluate("() => window.__PROTO_TIMINGS__")
    proto_info = page.evaluate("() => window.__PROTO_INFO__")
    mem_after_init = _read_cdp_heap(cdp, page)

    # Functional 12-feature verification
    _verify_12_features(page, base_url, name)

    # Reset count to 0 cleanly before latency benchmarks
    page.click("#btn-reset")
    page.wait_for_function("() => document.getElementById('counter-text')?.textContent === 'Count: 0'")

    latencies = _measure_latencies(page)
    heavy = _measure_heavy_responsiveness(page)
    mem_after_heavy = _read_cdp_heap(cdp, page)
    page.wait_for_timeout(500)
    mem_after_idle = _read_cdp_heap(cdp, page)

    # Warm reload in same context (browser HTTP cache active)
    httpx.post(f"{base_url}/_bench/reset", timeout=2.0)
    t1 = time.perf_counter()
    page.reload(wait_until="load")
    page.wait_for_function("() => window.__PROTO_READY__ === true", timeout=60000)
    warm_wall_ms = round((time.perf_counter() - t1) * 1000.0, 2)
    page.wait_for_timeout(150)
    warm_entries = httpx.get(f"{base_url}/_bench/net", timeout=2.0).json()["requests"]
    warm_network = _summarize_wire_log(warm_entries)
    warm_timings = page.evaluate("() => window.__PROTO_TIMINGS__")

    assert console_errors == [], f"{name} console errors: {console_errors}"
    assert page_errors == [], f"{name} page errors: {page_errors}"

    context.close()
    return {
        "name": name,
        "route": route,
        "info": proto_info,
        "cold": {
            "wall_to_ready_ms": cold_wall_ms,
            "timings": cold_timings,
            "network": cold_network,
        },
        "warm": {
            "wall_to_ready_ms": warm_wall_ms,
            "timings": warm_timings,
            "network": warm_network,
        },
        "latencies": latencies,
        "responsiveness_heavy_compute": heavy,
        "memory": {
            "after_init": mem_after_init,
            "after_heavy": mem_after_heavy,
            "after_idle": mem_after_idle,
        },
        "console_errors": len(console_errors),
        "page_errors": len(page_errors),
    }


def main() -> None:
    port = _find_free_port()
    config = uvicorn.Config(demo_app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    base_url = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            if httpx.get(f"{base_url}/health", timeout=0.5).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.05)

    targets = [
        ("pyodide-main", "/pyodide/main"),
        ("pyodide-worker", "/pyodide/worker"),
        ("micropython-main", "/micropython/main"),
        ("micropython-worker", "/micropython/worker"),
        ("transcrypt", "/transcrypt/"),
    ]

    results: list[dict[str, Any]] = []
    chromium_version = ""
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            chromium_version = browser.version
            try:
                for name, route in targets:
                    print(f"Benchmarking {name} ({route})...")
                    res = benchmark_target(browser, base_url, name, route)
                    results.append(res)
                    print(
                        f"  OK: cold={res['cold']['wall_to_ready_ms']}ms "
                        f"warm={res['warm']['wall_to_ready_ms']}ms "
                        f"wire={res['cold']['network']['total_wire_kb']}kB "
                        f"heap={res['memory']['after_init']['js_heap_used_mb']}MB "
                        f"click={res['latencies']['click_median_ms']}ms "
                        f"maxRAF={res['responsiveness_heavy_compute']['max_raf_delta_ms']}ms"
                    )
            finally:
                browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=5)

    output = {
        "environment": {
            "os": platform.platform(),
            "machine": platform.machine(),
            "processor": platform.processor(),
            "cpu_count": os.cpu_count(),
            "host_python": sys.version.split()[0],
            "chromium_version": chromium_version,
            "runtime_versions": {
                "pyodide": "314.0.8",
                "micropython_wasm": "1.29.0-6",
                "transcrypt": "3.9.5",
            },
        },
        "results": results,
    }
    RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    RESULTS_PATH.write_text(json.dumps(output, indent=2), encoding="utf-8")
    print(f"Saved results to {RESULTS_PATH}")


if __name__ == "__main__":
    main()
