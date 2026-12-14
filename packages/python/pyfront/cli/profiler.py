"""Runtime startup & interaction profiler backing `pyfront profile`."""

from __future__ import annotations

import importlib
import socket
import sys
import threading
import time
from typing import Any

import uvicorn


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def profile_app(
    target: str,
    *,
    include_warm: bool = True,
    timeout_seconds: float = 30.0,
) -> dict[str, Any]:
    """Boot a PyFront app locally and measure cold/warm startup, memory, and runtime timings."""
    try:
        import httpx
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError(
            "pyfront profile requires `httpx` and `playwright` dev extras installed."
        ) from exc

    mod_name, attr_name = target.split(":", 1) if ":" in target else (target, "app")
    if "" not in sys.path:
        sys.path.insert(0, "")
    mod = importlib.import_module(mod_name)
    app_obj = getattr(mod, attr_name)
    asgi = getattr(app_obj, "asgi_app", app_obj)

    port = _find_free_port()
    srv = uvicorn.Server(uvicorn.Config(asgi, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{port}"

    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        try:
            if httpx.get(f"{base_url}/_pyfront/health", timeout=0.5).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.05)
    else:
        srv.should_exit = True
        thread.join(timeout=3)
        raise RuntimeError("Target application server failed to start for profiling.")

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            ctx = browser.new_context()

            def _measure_visit() -> dict[str, Any]:
                page = ctx.new_page()
                t0 = time.perf_counter()
                page.goto(f"{base_url}/?profile=1", wait_until="domcontentloaded")
                page.wait_for_selector("#pf-shell-loader, [data-pf-id]", timeout=10000)
                shell_ms = (time.perf_counter() - t0) * 1000.0
                page.wait_for_function(
                    "() => window.__PYFRONT_RUNTIME__?.lifecycle === 'ready'",
                    timeout=int(timeout_seconds * 1000),
                )
                tti_ms = (time.perf_counter() - t0) * 1000.0
                diag = page.evaluate("() => window.__PYFRONT_RUNTIME__.diagnostics()")
                tel = page.evaluate("() => window.__PYFRONT_RUNTIME__.getTelemetry()")
                page.wait_for_timeout(350)
                page.close()
                return {
                    "shell_visible_ms": round(shell_ms, 2),
                    "tti_ms": round(tti_ms, 2),
                    "timings": diag.get("timings", {}),
                    "snapshot_hit": diag.get("snapshotHit", False),
                    "lifecycle": diag.get("lifecycle"),
                    "patch_count": diag.get("patchCount", 0),
                    "wasm_mb": round((tel.get("wasmBytes", 0) or 0) / (1024 * 1024), 2),
                    "info": tel.get("info") or {},
                }

            cold = _measure_visit()
            result: dict[str, Any] = {"target": target, "cold": cold}
            if include_warm:
                result["warm"] = _measure_visit()
            browser.close()
            return result
    finally:
        srv.should_exit = True
        thread.join(timeout=5)


def format_profile_report(data: dict[str, Any]) -> str:
    cold = data["cold"]
    lines = [
        f"PyFront Profile ({data['target']})",
        f"  Cold Shell: {cold['shell_visible_ms']} ms | Cold TTI: {cold['tti_ms']} ms "
        f"| Wasm: {cold['wasm_mb']} MB | Patches: {cold['patch_count']}",
    ]
    ct = cold.get("timings", {})
    lines.append(
        f"    boot={ct.get('pyodideBootMs', 0):.1f}ms, pyimport={ct.get('pyimportMs', 0):.1f}ms, "
        f"mount={ct.get('appMountMs', 0):.1f}ms"
    )
    if "warm" in data:
        warm = data["warm"]
        wt = warm.get("timings", {})
        lines.append(
            f"  Warm Shell: {warm['shell_visible_ms']} ms | Warm TTI: {warm['tti_ms']} ms "
            f"| snapshot_hit={warm['snapshot_hit']}"
        )
        lines.append(
            f"    boot={wt.get('pyodideBootMs', 0):.1f}ms, "
            f"pyimport={wt.get('pyimportMs', 0):.1f}ms, "
            f"mount={wt.get('appMountMs', 0):.1f}ms"
        )
    return "\n".join(lines)
