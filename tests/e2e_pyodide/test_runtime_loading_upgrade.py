"""Browser verification for the framework runtime startup and cache lifecycle."""

from __future__ import annotations

import asyncio
import importlib.util
import platform
import socket
import sys
import threading
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
import uvicorn
from playwright.sync_api import BrowserContext, Page, sync_playwright
from starlette.responses import Response
from starlette.routing import Route

from pyfront.browser_runtime.assets import PYODIDE_VERSION, THREE_VERSION
from pyfront.cli.main import main as cli_main

pytestmark = pytest.mark.browser


def _find_free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _load_generated_app(project: Path) -> Any:
    spec = importlib.util.spec_from_file_location(
        f"runtime_loading_app_{project.name}", project / "app.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _start_server(app: Any) -> tuple[str, uvicorn.Server, threading.Thread]:
    port = _find_free_port()
    server = uvicorn.Server(
        uvicorn.Config(app.asgi_app, host="127.0.0.1", port=port, log_level="warning")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        try:
            if httpx.get(f"{base_url}/_pyfront/health", timeout=0.5).status_code == 200:
                return base_url, server, thread
        except httpx.HTTPError:
            time.sleep(0.05)
    server.should_exit = True
    thread.join(timeout=2)
    raise AssertionError("Generated PyFront application did not start.")


def _wait_runtime_ready(page: Page) -> None:
    page.wait_for_function(
        "() => window.__PYFRONT_RUNTIME__?.lifecycle === 'ready'",
        timeout=90000,
    )


def _attach_lifecycle_probe(page: Page) -> None:
    page.add_init_script(
        """(() => {
          window.__pyfrontLifecycle = [];
          window.addEventListener("pyfront:lifecycle", (event) => {
            window.__pyfrontLifecycle.push({...event.detail, at: performance.now()});
          });
        })();"""
    )


def _create_generated_multipage_project(project: Path) -> Any:
    assert cli_main(["create", str(project), "--template", "multipage"]) == 0
    client_source = '''from __future__ import annotations

import asyncio
import pyfront as pf

router = pf.Router()

def index_page() -> pf.VNode:
    count = pf.state(0)
    results = pf.state("")

    async def concurrent_rpc() -> None:
        values = await asyncio.gather(
            pf.rpc("delayed_echo", 1),
            pf.rpc("delayed_echo", 2),
        )
        results.set(str(values))

    return pf.Page(
        pf.Column(
            pf.Button("Increment", on_click=lambda: count.set(count.peek() + 1)),
            pf.Button("Fail Python", on_click=lambda: 1 / 0),
            pf.Text(lambda: f"Browser Python count: {count.value}", test_id="python-count"),
            pf.Button("Concurrent RPC", on_click=concurrent_rpc),
            pf.Text(results, test_id="rpc-results"),
            pf.Link("About", to="/about"),
            gap="sm",
        )
    )

def about() -> pf.VNode:
    return pf.Page(pf.Text("About route", test_id="about-route"), pf.Link("Home", to="/"))

router.add_route("/", index_page)
router.add_route("/about", about)

def home() -> pf.VNode:
    return router()
'''
    (project / "client" / "main.py").write_text(client_source, encoding="utf-8")
    module = _load_generated_app(project)

    @module.app.server("delayed_echo")
    async def delayed_echo(value: int) -> int:
        await asyncio.sleep(0.3 if value == 1 else 0.02)
        return value

    return module.app


def _runtime_asset_responses(responses: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        item
        for item in responses
        if "/_pyfront/pyodide/" in item["url"]
        or "/_pyfront/three/" in item["url"]
        or "/_pyfront/packages/" in item["url"]
    ]


@pytest.mark.parametrize("browser_name", ["chromium", "firefox", "webkit"])
def test_generated_app_cold_warm_runtime_and_cache_integrity(
    tmp_path: Path, browser_name: str
) -> None:
    app = _create_generated_multipage_project(tmp_path / "generated-app")
    base_url, server, thread = _start_server(app)
    profile_dir = tmp_path / "browser-profile"
    cold_responses: list[dict[str, Any]] = []
    warm_responses: list[dict[str, Any]] = []

    try:
        with sync_playwright() as playwright:
            browser_type = getattr(playwright, browser_name)
            context: BrowserContext = browser_type.launch_persistent_context(
                str(profile_dir), headless=True, service_workers="allow"
            )
            page = context.new_page()
            _attach_lifecycle_probe(page)
            page.on(
                "response",
                lambda response: cold_responses.append(
                    {
                        "url": response.url,
                        "headers": response.headers,
                        "status": response.status,
                    }
                ),
            )
            page.goto(base_url, wait_until="domcontentloaded")

            assert page.locator("#pf-shell-loader").is_visible()
            cold_metrics = page.evaluate(
                """() => {
                  const nav = performance.getEntriesByType("navigation")[0];
                  return {
                    shellReadyMs: nav.domContentLoadedEventEnd - nav.startTime,
                    runtime: window.__PYFRONT_RUNTIME__.lifecycle
                  };
                }"""
            )
            assert cold_metrics["runtime"] != "ready"
            concurrent_initialization = page.evaluate(
                """async () => {
                  await Promise.all(Array.from({length: 8}, () =>
                    window.__PYFRONT_RUNTIME__.ensureReady()
                  ));
                  return window.__PYFRONT_RUNTIME__.workerStartCount;
                }"""
            )
            assert concurrent_initialization == 1
            _wait_runtime_ready(page)
            page.get_by_test_id("python-count").wait_for()
            cold_resource_timings = page.evaluate(
                """() => performance.getEntriesByType("resource")
                  .filter(entry => /\\/_pyfront\\/(pyodide|three|packages)\\//.test(entry.name))
                  .map(entry => ({
                    name: entry.name,
                    transferSize: entry.transferSize,
                    encodedBodySize: entry.encodedBodySize
                  }))"""
            )
            cold_initial_assets = _runtime_asset_responses(cold_responses)

            lifecycle = page.evaluate("() => window.__pyfrontLifecycle")
            raw_states = {event["rawState"] for event in lifecycle}
            assert "downloading" in raw_states
            assert "ready" in raw_states
            assert page.get_by_test_id("python-count").inner_text() == "Browser Python count: 0"

            start = page.evaluate("() => performance.now()")
            page.get_by_role("button", name="Increment").click()
            page.wait_for_function(
                """() => document.querySelector('[data-testid="python-count"]')
                  ?.textContent === 'Browser Python count: 1'"""
            )
            first_python_ms = page.evaluate("(start) => performance.now() - start", start)
            repeat_start = page.evaluate("() => performance.now()")
            page.get_by_role("button", name="Increment").click()
            page.wait_for_function(
                """() => document.querySelector('[data-testid="python-count"]')
                  ?.textContent === 'Browser Python count: 2'"""
            )
            repeat_python_ms = page.evaluate(
                "(start) => performance.now() - start", repeat_start
            )
            page.get_by_role("button", name="Fail Python").click()
            page.wait_for_timeout(100)
            assert page.evaluate("() => window.__PYFRONT_RUNTIME__.lifecycle") == "ready"
            page.get_by_role("button", name="Increment").click()
            page.wait_for_function(
                """() => document.querySelector('[data-testid="python-count"]')
                  ?.textContent === 'Browser Python count: 3'"""
            )

            parallel_ready = page.evaluate(
                """async () => {
                  await Promise.all(Array.from({length: 8}, () =>
                    window.__PYFRONT_RUNTIME__.ensureReady()
                  ));
                  return window.__PYFRONT_RUNTIME__.workerStartCount;
                }"""
            )
            assert parallel_ready == 1

            page.get_by_role("button", name="Concurrent RPC").click()
            page.wait_for_function(
                """() => document.querySelector('[data-testid="rpc-results"]')
                  ?.textContent === '[1, 2]'"""
            )
            worker_count = page.evaluate("() => window.__PYFRONT_RUNTIME__.workerStartCount")
            page.get_by_role("link", name="About").click()
            page.get_by_test_id("about-route").wait_for()
            page.get_by_role("link", name="Home").click()
            page.get_by_test_id("python-count").wait_for()
            assert (
                page.evaluate("() => window.__PYFRONT_RUNTIME__.workerStartCount")
                == worker_count
            )

            page.wait_for_function(
                "() => navigator.serviceWorker?.controller !== null",
                timeout=15000,
            )
            page.reload(wait_until="domcontentloaded")
            _wait_runtime_ready(page)
            page.wait_for_function(
                "() => window.__PYFRONT_RUNTIME__.workerStartCount === 1"
            )

            asset_url = "/_pyfront/pyodide/314.0.8/pyodide.mjs"
            warm_marker = page.evaluate(
                """async (url) => {
                  const response = await fetch(url);
                  return {
                    status: response.status,
                    marker: response.headers.get("X-PyFront-Runtime-Cache"),
                    byteLength: (await response.arrayBuffer()).byteLength
                  };
                }""",
                asset_url,
            )
            assert warm_marker["status"] == 200 and warm_marker["marker"] == "HIT"
            assert warm_marker["byteLength"] > 0
            current_three_cache = page.evaluate(
                """async (url) => {
                  const first = await fetch(url);
                  const second = await fetch(url);
                  return [
                    first.status,
                    second.status,
                    second.headers.get("X-PyFront-Runtime-Cache")
                  ];
                }""",
                "/_pyfront/three/0.187.0/build/three.module.js",
            )
            assert current_three_cache == [200, 200, "HIT"]

            cache_name = page.evaluate(
                "() => caches.keys().then(keys => keys.find(k => k.startsWith('pyfront-runtime-')))"
            )
            assert cache_name and "314.0.8" in cache_name and "0.187.0" in cache_name

            corruptions = page.evaluate(
                """async ({cacheName, url, kind}) => {
                  const results = [];
                  for (const corruption of ["corrupt", "empty", "wrong-type"]) {
                    const cache = await caches.open(cacheName);
                    const headers = new Headers({"content-type": "application/javascript"});
                    headers.set("X-PyFront-Runtime-Cache", "HIT");
                    headers.set("X-PyFront-Cached-Bytes", "3");
                    headers.set("X-PyFront-Runtime-SHA256", "00");
                    const body = corruption === "empty"
                      ? new Uint8Array()
                      : new TextEncoder().encode("bad");
                    if (corruption === "wrong-type") headers.set("content-type", "text/plain");
                    await cache.delete(new URL(url, location.href).href);
                    await cache.put(url, new Response(body, {status: 200, headers}));
                    const response = await fetch(url);
                    results.push({
                      kind: corruption,
                      status: response.status,
                      marker: response.headers.get("X-PyFront-Runtime-Cache"),
                      byteLength: (await response.arrayBuffer()).byteLength
                    });
                  }
                  return results;
                }""",
                {"cacheName": cache_name, "url": asset_url, "kind": "corrupt"},
            )
            assert all(item["status"] == 200 and item["byteLength"] > 0 for item in corruptions)
            assert all(item["marker"] is None for item in corruptions)

            recovered = page.evaluate(
                """async (url) => {
                  const response = await fetch(url);
                  return [response.status, response.headers.get("X-PyFront-Runtime-Cache")];
                }""",
                asset_url,
            )
            assert recovered == [200, "HIT"]

            context.close()

            context = browser_type.launch_persistent_context(
                str(profile_dir), headless=True, service_workers="allow"
            )
            page = context.new_page()
            _attach_lifecycle_probe(page)
            warm_responses.clear()
            page.on(
                "response",
                lambda response: warm_responses.append(
                    {
                        "url": response.url,
                        "headers": response.headers,
                        "status": response.status,
                    }
                ),
            )
            page.goto(base_url, wait_until="domcontentloaded")
            warm_shell_ready_ms = page.evaluate(
                """() => {
                  const nav = performance.getEntriesByType("navigation")[0];
                  return nav.domContentLoadedEventEnd - nav.startTime;
                }"""
            )
            _wait_runtime_ready(page)
            warm_lifecycle = page.evaluate("() => window.__pyfrontLifecycle")
            warm_runtime_ready_ms = next(
                event["at"]
                for event in warm_lifecycle
                if event["rawState"] == "ready"
            ) - warm_shell_ready_ms
            assert page.get_by_test_id("python-count").is_visible()
            interpreter_reinitialized = (
                page.get_by_test_id("python-count").inner_text()
                == "Browser Python count: 0"
            )
            assert interpreter_reinitialized
            warm_resource_timings = page.evaluate(
                """() => performance.getEntriesByType("resource")
                  .filter(entry => /\\/_pyfront\\/(pyodide|three|packages)\\//.test(entry.name))
                  .map(entry => ({
                    name: entry.name,
                    transferSize: entry.transferSize,
                    encodedBodySize: entry.encodedBodySize
                  }))"""
            )
            warm_initial_assets = _runtime_asset_responses(warm_responses)
            persistence_marker = page.evaluate(
                """async (url) => {
                  const response = await fetch(url);
                  return [response.status, response.headers.get("X-PyFront-Runtime-Cache")];
                }""",
                asset_url,
            )
            assert persistence_marker == [200, "HIT"]
            if browser_name == "chromium":
                quota_session = context.new_cdp_session(page)
                quota_session.send(
                    "Storage.overrideQuotaForOrigin",
                    {"origin": base_url, "quotaSize": 1},
                )
                quota_fallback = page.evaluate(
                    """async ({cacheName, url}) => {
                      const cache = await caches.open(cacheName);
                      await cache.delete(new URL(url, location.href).href);
                      const response = await fetch(url);
                      return [
                        response.status,
                        response.headers.get("X-PyFront-Runtime-Cache"),
                        (await response.arrayBuffer()).byteLength
                      ];
                    }""",
                    {"cacheName": cache_name, "url": asset_url},
                )
                assert quota_fallback[0] == 200 and quota_fallback[1] is None
                assert quota_fallback[2] > 0
                quota_session.send(
                    "Storage.overrideQuotaForOrigin",
                    {"origin": base_url, "quotaSize": 1024 * 1024 * 1024},
                )
                quota_session.detach()
            page.get_by_role("button", name="Increment").click()
            page.wait_for_function(
                """() => document.querySelector('[data-testid="python-count"]')
                  ?.textContent === 'Browser Python count: 1'"""
            )
            worker_count_warm = page.evaluate("() => window.__PYFRONT_RUNTIME__.workerStartCount")
            assert worker_count_warm == 1

            warm_hits = sum(
                item["headers"].get("x-pyfront-runtime-cache") == "HIT"
                for item in warm_initial_assets
            )
            cold_response_bytes = sum(
                int(item["headers"].get("content-length", "0") or "0")
                for item in cold_initial_assets
            )
            warm_transfer_bytes = sum(item["transferSize"] for item in warm_resource_timings)
            cold_transfer_bytes = sum(item["transferSize"] for item in cold_resource_timings)
            assert cold_initial_assets
            assert warm_hits == len(warm_initial_assets)
            print(
                "Runtime measurements:",
                {
                    "browser": {
                        "chromium": "Chromium",
                        "firefox": "Firefox",
                        "webkit": "WebKit",
                    }[browser_name],
                    "browser_version": context.browser.version if context.browser else "unknown",
                    "operating_system": platform.platform(),
                    "shell_ready_ms": cold_metrics["shellReadyMs"],
                    "runtime_ready_ms": next(
                        event["at"] for event in lifecycle if event["rawState"] == "ready"
                    ) - cold_metrics["shellReadyMs"],
                    "warm_shell_ready_ms": warm_shell_ready_ms,
                    "warm_runtime_ready_ms": warm_runtime_ready_ms,
                    "first_python_interaction_ms": first_python_ms,
                    "repeated_python_interaction_ms": repeat_python_ms,
                    "cold_asset_responses": len(cold_initial_assets),
                    "cold_asset_content_length_bytes": cold_response_bytes,
                    "cold_resource_timing_transfer_bytes": cold_transfer_bytes,
                    "warm_asset_responses": len(warm_initial_assets),
                    "warm_cache_hits": warm_hits,
                    "warm_resource_timing_transfer_bytes": warm_transfer_bytes,
                    "warm_resource_timing_encoded_body_bytes": sum(
                        item["encodedBodySize"] for item in warm_resource_timings
                    ),
                    "worker_count_cold_and_warm": [worker_count, worker_count_warm],
                    "python_interpreter_reinitialized": interpreter_reinitialized,
                },
            )

            old_runtime_cache = cache_name
            app_cache = "application-owned-cache-v1"
            page.evaluate(
                """async (name) => {
                  const cache = await caches.open(name);
                  await cache.put(
                    new URL("/app-cache-sentinel", location.href).href,
                    new Response("preserve")
                  );
                }""",
                app_cache,
            )
            next_pyodide_version = "314.0.9-test"
            next_three_version = "0.188.0-test"
            upgrade_state = {"pyodide_unavailable": True}

            async def serve_next_pyodide(_request: Any) -> Response:
                if upgrade_state["pyodide_unavailable"]:
                    return Response("Unavailable", status_code=503)
                return Response(
                    "export const testRuntimeVersion = '314.0.9-test';",
                    media_type="application/javascript",
                )

            async def serve_next_three(_request: Any) -> Response:
                return Response(
                    "export const testThreeVersion = '0.188.0-test';",
                    media_type="application/javascript",
                )

            app.asgi_app.router.routes.insert(
                0,
                Route(
                    f"/_pyfront/pyodide/{next_pyodide_version}/{{path:path}}",
                    serve_next_pyodide,
                    methods=["GET"],
                ),
            )
            app.asgi_app.router.routes.insert(
                0,
                Route(
                    f"/_pyfront/three/{next_three_version}/{{path:path}}",
                    serve_next_three,
                    methods=["GET"],
                ),
            )
            next_sw_source = (
                Path(__file__).resolve().parents[2]
                / "packages"
                / "python"
                / "pyfront"
                / "browser_runtime"
                / "bridge"
                / "sw.js"
            ).read_text(encoding="utf-8")
            next_sw_source = next_sw_source.replace(
                "__PYODIDE_VERSION__", next_pyodide_version
            ).replace("__THREE_VERSION__", next_three_version)

            async def serve_next_service_worker(_request: Any) -> Response:
                return Response(
                    next_sw_source,
                    media_type="application/javascript",
                    headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"},
                )

            app.asgi_app.router.routes.insert(
                0, Route("/sw.js", serve_next_service_worker, methods=["GET"])
            )
            page.evaluate(
                """async () => {
                  for (const registration of await navigator.serviceWorker.getRegistrations()) {
                    await registration.unregister();
                  }
                  const scriptUrl = new URL(
                    "/sw.js?version-transition=1",
                    location.href
                  ).href;
                  const registration = await navigator.serviceWorker.register(
                    scriptUrl,
                    {scope: "/"}
                  );
                  await new Promise((resolve, reject) => {
                    const deadline = Date.now() + 15000;
                    const check = () => {
                      if (
                        registration.active?.state === "activated" &&
                        registration.active.scriptURL === scriptUrl &&
                        navigator.serviceWorker.controller?.scriptURL === scriptUrl
                      ) return resolve();
                      if (Date.now() > deadline) {
                        return reject(new Error("Versioned Service Worker activation timed out"));
                      }
                      setTimeout(check, 50);
                    };
                    check();
                  });
                }"""
            )
            post_activation_caches = page.evaluate("() => caches.keys()")
            assert old_runtime_cache not in post_activation_caches
            assert app_cache in post_activation_caches
            preserved_app_cache = page.evaluate(
                """async (name) => {
                  const cache = await caches.open(name);
                  const response = await cache.match(
                    new URL("/app-cache-sentinel", location.href).href
                  );
                  return response ? response.text() : null;
                }""",
                app_cache,
            )
            assert preserved_app_cache == "preserve"

            old_asset_after_upgrade = page.evaluate(
                """async (url) => {
                  const response = await fetch(url);
                  return [
                    response.status,
                    response.headers.get("X-PyFront-Runtime-Cache"),
                    (await response.arrayBuffer()).byteLength
                  ];
                }""",
                asset_url,
            )
            assert old_asset_after_upgrade[0] == 200
            assert old_asset_after_upgrade[1] is None
            assert old_asset_after_upgrade[2] > 0

            next_asset_url = (
                f"/_pyfront/pyodide/{next_pyodide_version}/pyodide.mjs"
            )
            unavailable_asset = page.evaluate(
                """async (url) => {
                  const response = await fetch(url);
                  return [response.status, response.headers.get("X-PyFront-Runtime-Cache")];
                }""",
                next_asset_url,
            )
            assert unavailable_asset == [503, None]
            next_cache_name = (
                f"pyfront-runtime-pyodide-{next_pyodide_version}"
                f"-three-{next_three_version}-v2"
            )
            assert next_cache_name in page.evaluate("() => caches.keys()")
            assert page.evaluate(
                """async ({cacheName, url}) => {
                  const cache = await caches.open(cacheName);
                  return !(await cache.match(new URL(url, location.href).href));
                }""",
                {"cacheName": next_cache_name, "url": next_asset_url},
            )
            upgrade_state["pyodide_unavailable"] = False
            next_asset_network = page.evaluate(
                """async (url) => {
                  const response = await fetch(url);
                  return [response.status, response.headers.get("X-PyFront-Runtime-Cache")];
                }""",
                next_asset_url,
            )
            assert next_asset_network == [200, None]
            next_asset_cache_hit = page.evaluate(
                """async (url) => {
                  const response = await fetch(url);
                  return [response.status, response.headers.get("X-PyFront-Runtime-Cache")];
                }""",
                next_asset_url,
            )
            assert next_asset_cache_hit == [200, "HIT"]

            next_three_url = (
                f"/_pyfront/three/{next_three_version}/build/three.module.js"
            )
            next_three_network = page.evaluate(
                """async (url) => {
                  const response = await fetch(url);
                  return [response.status, response.headers.get("X-PyFront-Runtime-Cache")];
                }""",
                next_three_url,
            )
            assert next_three_network == [200, None]
            next_three_cache_hit = page.evaluate(
                """async (url) => {
                  const response = await fetch(url);
                  return [response.status, response.headers.get("X-PyFront-Runtime-Cache")];
                }""",
                next_three_url,
            )
            assert next_three_cache_hit == [200, "HIT"]
            context.close()
    finally:
        server.should_exit = True
        thread.join(timeout=5)


@pytest.mark.parametrize("browser_name", ["chromium", "firefox", "webkit"])
def test_runtime_flags_and_failed_service_worker_registration(
    tmp_path: Path, browser_name: str
) -> None:
    project = tmp_path / "generated-disabled-runtime"
    assert cli_main(["create", str(project), "--template", "minimal"]) == 0
    project_config = (project / "pyfront.toml").read_text(encoding="utf-8")
    project_config = project_config.replace("background_start = true", "background_start = false")
    (project / "pyfront.toml").write_text(project_config, encoding="utf-8")
    app = _load_generated_app(project).app
    worker_source = (
        Path(__file__).resolve().parents[2]
        / "packages"
        / "python"
        / "pyfront"
        / "browser_runtime"
        / "bridge"
        / "worker.js"
    ).read_text(encoding="utf-8")
    worker_source += """
self.addEventListener("message", (event) => {
  if (event.data?.type === "pyfront-test-worker-error") {
    throw new Error("Simulated worker runtime error");
  }
});
"""

    async def serve_test_worker(_request: Any) -> Response:
        return Response(worker_source, media_type="application/javascript")

    app.asgi_app.router.routes.insert(
        0, Route("/_pyfront/bridge/worker.js", serve_test_worker, methods=["GET"])
    )
    base_url, server, thread = _start_server(app)
    try:
        with sync_playwright() as playwright:
            browser_type = getattr(playwright, browser_name)
            browser = browser_type.launch(headless=True)
            context = browser.new_context(service_workers="allow")
            context.add_init_script(
                """(() => {
                  const NativeWorker = window.Worker;
                  window.__pyfrontTestWorkers = [];
                  window.Worker = class extends NativeWorker {
                    constructor(...args) {
                      super(...args);
                      window.__pyfrontTestWorkers.push(this);
                    }
                  };
                })();"""
            )
            context.route("**/sw.js", lambda route: route.abort())
            pyodide_requests = {"interrupt": True}

            def fail_first_pyodide_request(route: Any) -> None:
                if pyodide_requests["interrupt"]:
                    route.abort()
                else:
                    route.continue_()

            page = context.new_page()
            page.route("**/_pyfront/pyodide/**", fail_first_pyodide_request)
            page.goto(base_url, wait_until="domcontentloaded")
            assert page.locator("#pf-shell-loader").is_visible()
            page.wait_for_function(
                "() => window.__PYFRONT_RUNTIME__?.lifecycle === 'not_started'"
            )
            assert page.evaluate("() => navigator.serviceWorker.controller") is None
            failure = page.evaluate(
                """() => window.__PYFRONT_RUNTIME__.ensureReady()
                  .then(() => "unexpected success", error => error.message)"""
            )
            assert "failed" in failure.lower() or "http" in failure.lower()
            assert page.locator("#pf-runtime-error").is_visible()
            pyodide_requests["interrupt"] = False
            page.evaluate("() => window.__PYFRONT_RUNTIME__.retry()")
            _wait_runtime_ready(page)
            assert page.get_by_text("Browser Python count: 0").is_visible()
            assert page.evaluate("() => window.__PYFRONT_RUNTIME__.workerStartCount") == 2
            page.evaluate("() => window.__PYFRONT_RUNTIME__.dispose()")
            assert page.evaluate(
                "() => window.__PYFRONT_RUNTIME__.status === 'not_started' && "
                "!window.__PYFRONT_RUNTIME__.hasWorker()"
            )
            page.evaluate("() => window.__PYFRONT_RUNTIME__.ensureReady()")
            _wait_runtime_ready(page)
            assert page.evaluate("() => window.__PYFRONT_RUNTIME__.workerStartCount") == 3
            page.evaluate(
                """() => window.__pyfrontTestWorkers.at(-1).postMessage({
                  type: "pyfront-test-worker-error"
                })"""
            )
            page.wait_for_function(
                "() => window.__PYFRONT_RUNTIME__.workerStartCount === 4",
                timeout=15000,
            )
            _wait_runtime_ready(page)
            assert page.evaluate("() => window.__PYFRONT_RUNTIME__.workerStartCount") == 4
            context.close()

            unavailable_context = browser.new_context(service_workers="allow")
            unavailable_context.add_init_script(
                "Object.defineProperty(navigator, 'serviceWorker', {value: undefined});"
            )
            unavailable_page = unavailable_context.new_page()
            unavailable_page.goto(base_url, wait_until="domcontentloaded")
            unavailable_page.evaluate("() => window.__PYFRONT_RUNTIME__.ensureReady()")
            _wait_runtime_ready(unavailable_page)
            assert unavailable_page.get_by_text("Browser Python count: 0").is_visible()
            unavailable_context.close()
            browser.close()

            sw_source = (
                Path(__file__).resolve().parents[2]
                / "packages"
                / "python"
                / "pyfront"
                / "browser_runtime"
                / "bridge"
                / "sw.js"
            ).read_text(encoding="utf-8")
            sw_source = sw_source.replace(
                "__PYODIDE_VERSION__", PYODIDE_VERSION
            ).replace("__THREE_VERSION__", THREE_VERSION)
            cache_open = "return await caches.open(CACHE_NAME);"
            assert cache_open in sw_source
            sw_source = sw_source.replace(
                cache_open,
                'throw new Error("Cache Storage unavailable in test");',
            )

            async def serve_without_cache(_request: Any) -> Response:
                return Response(
                    content=sw_source,
                    media_type="application/javascript",
                    headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"},
                )

            app.asgi_app.router.routes.insert(
                0, Route("/sw.js", serve_without_cache, methods=["GET"])
            )
            browser = browser_type.launch(headless=True)
            cache_context = browser.new_context(service_workers="allow")
            cache_page = cache_context.new_page()
            cache_page.goto(base_url, wait_until="domcontentloaded")
            cache_page.evaluate("() => window.__PYFRONT_RUNTIME__.ensureReady()")
            _wait_runtime_ready(cache_page)
            cache_page.wait_for_function(
                "() => navigator.serviceWorker?.controller !== null",
                timeout=15000,
            )
            cache_fallback = cache_page.evaluate(
                """async () => {
                  const response = await fetch("/_pyfront/pyodide/314.0.8/pyodide.mjs");
                  return [response.status, response.headers.get("X-PyFront-Runtime-Cache")];
                }"""
            )
            assert cache_fallback == [200, None]
            assert cache_page.get_by_text("Browser Python count: 0").is_visible()
            cache_context.close()
            browser.close()

            no_service_worker_project = tmp_path / "generated-no-service-worker"
            assert (
                cli_main(["create", str(no_service_worker_project), "--template", "minimal"])
                == 0
            )
            config_path = no_service_worker_project / "pyfront.toml"
            config = config_path.read_text(encoding="utf-8").replace(
                "service_worker = true", "service_worker = false"
            )
            config_path.write_text(config, encoding="utf-8")
            no_service_worker_app = _load_generated_app(no_service_worker_project).app
            no_sw_url, no_sw_server, no_sw_thread = _start_server(no_service_worker_app)
            try:
                browser = browser_type.launch(headless=True)
                no_sw_context = browser.new_context(service_workers="allow")
                no_sw_page = no_sw_context.new_page()
                no_sw_page.goto(no_sw_url, wait_until="domcontentloaded")
                no_sw_page.evaluate("() => window.__PYFRONT_RUNTIME__.ensureReady()")
                _wait_runtime_ready(no_sw_page)
                assert no_sw_page.get_by_text("Browser Python count: 0").is_visible()
                assert (
                    no_sw_page.evaluate(
                        """() => navigator.serviceWorker.getRegistrations()
                          .then(items => items.length)"""
                    )
                    == 0
                )
                no_sw_context.close()
                browser.close()
            finally:
                no_sw_server.should_exit = True
                no_sw_thread.join(timeout=5)
    finally:
        server.should_exit = True
        thread.join(timeout=5)
