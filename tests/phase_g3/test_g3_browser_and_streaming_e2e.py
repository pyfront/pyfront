"""Real Chromium Playwright E2E tests for Phase G3 browser Python capabilities."""

from __future__ import annotations

import importlib.util
import socket
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx
import pytest
import uvicorn

from pyfront.browser_runtime.assets import resolve_pyodide_dir
from pyfront.cli.profiler import profile_app

pytestmark = pytest.mark.browser


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@contextmanager
def _running_asgi(asgi_app: Any) -> Iterator[str]:
    port = _find_free_port()
    srv = uvicorn.Server(uvicorn.Config(asgi_app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        try:
            if httpx.get(f"{base}/_pyfront/health", timeout=0.5).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.05)
    else:
        srv.should_exit = True
        thread.join(timeout=5)
        raise RuntimeError("G3 test Uvicorn server did not start cleanly.")
    try:
        yield base
    finally:
        srv.should_exit = True
        thread.join(timeout=5)


def _build_g3_e2e_app(tmp_path: Path) -> tuple[str, Any]:
    mod_name = "g3_e2e_single_app"
    src = '''
import asyncio
import pyfront as pf

SERVER_ONLY_TOKEN = "g3-server-only-secret"

app = pf.App(title="PyFront G3 E2E", debug=True)


@app.server
async def stream_tokens(count: int, delay: float, session):
    await session.emit("notice", {"text": "Stream started on CPython"})
    for i in range(count):
        await asyncio.sleep(delay)
        yield f"tok-{i}"
    await session.emit("notice", {"text": "Stream finished on CPython"})


@app.upload
async def accept_file(filename: str, content: bytes, sha256: str):
    return {"accepted": filename, "bytes": len(content), "sha256": sha256}


@pf.client
def format_count(n: int) -> str:
    return f"Count: {n}"


@app.page("/")
def home():
    count = pf.state(0)
    stream_log = pf.state("")
    cancel_status = pf.state("")
    push_msg = pf.state("waiting")
    file_info = pf.state("none")
    upload_info = pf.state("idle")
    box_wide = pf.state(False)
    show_box = pf.state(True)
    resize_events = pf.state(0)
    last_width = pf.state(0.0)
    active_stream = {"handle": None}

    pf.on_server_event("notice", lambda data: push_msg.set(str(data.get("text", ""))))

    def inc_local():
        count.set(count.value + 1)
        pf.browser.session_storage.set("pf_draft_count", str(count.value))

    async def run_stream():
        stream_log.set("")
        items = []
        async for chunk in pf.rpc_stream("stream_tokens", 3, 0.02):
            items.append(chunk)
            stream_log.set(",".join(items))

    async def run_cancellable_stream():
        stream = pf.rpc_stream("stream_tokens", 40, 0.05)
        active_stream["handle"] = stream
        cancel_status.set("running")
        got = []
        async for chunk in stream:
            got.append(chunk)
            if len(got) == 1:
                await stream.cancel()
        cancel_status.set(f"cancelled={stream.cancelled};got={len(got)}")

    async def pick_and_upload():
        picked = await pf.browser.files.pick(accept=[".txt"], max_size_bytes=64_000)
        if not picked:
            return
        bf = picked[0]
        raw = await bf.read_bytes()
        text = raw.decode("utf-8")
        preview = await bf.preview_url()
        has_blob = preview.startswith("blob:")
        bf.revoke_preview(preview)
        file_info.set(f"{bf.name}:{len(raw)}:{text}:blob={has_blob}")

        progress_marks = []
        resp = await bf.upload(
            on_progress=lambda loaded, total, pct: progress_marks.append(round(pct))
        )
        srv_file = resp.get("file", {})
        up_res = resp.get("result", {})
        pct_val = progress_marks[-1] if progress_marks else 0
        upload_info.set(
            f"uploaded={srv_file.get('size')};accepted={up_res.get('accepted')};p={pct_val}"
        )

    def do_download():
        pf.browser.files.download_bytes("exported.txt", b"Exported from Pyodide")

    def trigger_dbg_error():
        raise ValueError("boom-dbg")

    def ResizablePanel():
        def on_resized(dim):
            resize_events.set(resize_events.value + 1)
            last_width.set(float(dim.get("width", 0.0)))

        pf.browser.observe_resize("resize-box", on_resized)
        return pf.Column(
            pf.Text(
                lambda: f"Resize events={resize_events.value} width={int(last_width.value)}",
                test_id="resize-status",
            ),
            test_id="resize-box",
            style=lambda: {
                "width": "240px" if box_wide.value else "120px",
                "height": "40px",
                "border": "1px solid #888",
            },
        )

    return pf.Page(
        pf.Column(
            pf.Heading("G3 E2E"),
            pf.Text(lambda: format_count(count.value), test_id="count-val"),
            pf.Button("Inc", test_id="btn-inc", on_click=inc_local),
            pf.Button("Run Stream", test_id="btn-stream", on_click=run_stream),
            pf.Text(lambda: stream_log.value, test_id="stream-val"),
            pf.Button("Run Cancel", test_id="btn-cancel-test", on_click=run_cancellable_stream),
            pf.Text(lambda: cancel_status.value, test_id="cancel-val"),
            pf.Text(lambda: push_msg.value, test_id="push-val"),
            pf.Button("Pick File", test_id="btn-pick", on_click=pick_and_upload),
            pf.Text(lambda: file_info.value, test_id="file-val"),
            pf.Text(lambda: upload_info.value, test_id="upload-val"),
            pf.Button("Download File", test_id="btn-dl", on_click=do_download),
            pf.Button(
                "Toggle Width",
                test_id="btn-resize",
                on_click=lambda: box_wide.set(not box_wide.value),
            ),
            pf.Button(
                "Toggle Box Mount",
                test_id="btn-unmount-box",
                on_click=lambda: show_box.set(not show_box.value),
            ),
            pf.Dynamic(
                lambda: ResizablePanel() if show_box.value else pf.Text("Box Hidden"),
                key_fn=lambda: show_box.value,
            ),
            pf.Button("Crash Handler", test_id="btn-err", on_click=trigger_dbg_error),
        )
    )
'''
    fpath = tmp_path / f"{mod_name}.py"
    fpath.write_text(src, encoding="utf-8")
    spec = importlib.util.spec_from_file_location(mod_name, fpath)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod_name, mod.app


def test_g3_single_file_streaming_files_observers_and_errors_e2e(tmp_path: Path) -> None:
    if resolve_pyodide_dir() is None:
        pytest.skip("Self-hosted Pyodide runtime assets missing.")
    pw = pytest.importorskip("playwright.sync_api")

    mod_name, app = _build_g3_e2e_app(tmp_path)
    try:
        with _running_asgi(app.asgi_app) as base_url, pw.sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            ctx = browser.new_context(accept_downloads=True)
            page = ctx.new_page()
            console_errors: list[str] = []
            page.on(
                "console",
                lambda m: console_errors.append(m.text) if m.type == "error" else None,
            )

            page.goto(base_url, wait_until="domcontentloaded")
            page.wait_for_function(
                "() => window.__PYFRONT_RUNTIME__?.lifecycle === 'ready'",
                timeout=35000,
            )

            # 1. Local @pf.client interaction with zero backend requests + session_storage
            reqs: list[str] = []
            page.on("request", lambda r: reqs.append(r.url))
            page.get_by_test_id("btn-inc").click()
            page.wait_for_timeout(120)
            assert page.get_by_test_id("count-val").inner_text() == "Count: 1"
            assert reqs == []
            assert page.evaluate("() => sessionStorage.getItem('pf_draft_count')") == "1"

            # 2. Streaming @app.server + ordered session.emit server push
            page.get_by_test_id("btn-stream").click()
            page.wait_for_function(
                "() => document.querySelector('[data-testid=\"stream-val\"]')"
                "?.textContent === 'tok-0,tok-1,tok-2'",
                timeout=10000,
            )
            assert page.get_by_test_id("push-val").inner_text() == "Stream finished on CPython"

            # 3. Stream cancellation
            page.get_by_test_id("btn-cancel-test").click()
            page.wait_for_function(
                "() => (document.querySelector('[data-testid=\"cancel-val\"]')"
                "?.textContent || '').includes('cancelled=True')",
                timeout=10000,
            )

            # 4. File picker, binary Transferable read, blob preview, upload, download
            with page.expect_file_chooser() as fc_info:
                page.get_by_test_id("btn-pick").click()
            fc_info.value.set_files(
                {
                    "name": "hello.txt",
                    "mimeType": "text/plain",
                    "buffer": b"Binary PyFront Data",
                }
            )
            page.wait_for_function(
                "() => (document.querySelector('[data-testid=\"upload-val\"]')"
                "?.textContent || '').includes('accepted=hello.txt')",
                timeout=10000,
            )
            assert (
                page.get_by_test_id("file-val").inner_text()
                == "hello.txt:19:Binary PyFront Data:blob=True"
            )
            up_txt = page.get_by_test_id("upload-val").inner_text()
            assert "uploaded=19;accepted=hello.txt;p=100" in up_txt

            with page.expect_download() as dl_info:
                page.get_by_test_id("btn-dl").click()
            dl = dl_info.value
            assert dl.suggested_filename == "exported.txt"
            assert Path(dl.path()).read_bytes() == b"Exported from Pyodide"

            # 5. ResizeObserver live tracking + automatic observer cleanup on Show unmount
            page.wait_for_function(
                "() => (window.__PYFRONT_RUNTIME__.diagnostics().activeObservers || 0) >= 1",
                timeout=5000,
            )
            page.get_by_test_id("btn-resize").click()
            page.wait_for_function(
                "() => (document.querySelector('[data-testid=\"resize-status\"]')"
                "?.textContent || '').includes('width=238')",
                timeout=5000,
            )
            page.get_by_test_id("btn-unmount-box").click()
            page.wait_for_function(
                "() => window.__PYFRONT_RUNTIME__.diagnostics().activeObservers === 0",
                timeout=5000,
            )

            # 6. Structured Python traceback in debug=True banner
            page.get_by_test_id("btn-err").click()
            page.wait_for_selector("#pf-runtime-banner pre.pf-traceback", timeout=5000)
            banner_txt = page.locator("#pf-runtime-banner").inner_text()
            assert "ValueError: boom-dbg" in banner_txt

            assert console_errors == []
            browser.close()
    finally:
        sys.modules.pop(mod_name, None)


def test_g3_snapshot_corruption_fallback_and_worker_crash_recovery(tmp_path: Path) -> None:
    if resolve_pyodide_dir() is None:
        pytest.skip("Self-hosted Pyodide runtime assets missing.")
    pw = pytest.importorskip("playwright.sync_api")

    mod_name, app = _build_g3_e2e_app(tmp_path)
    try:
        with _running_asgi(app.asgi_app) as base_url, pw.sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            ctx = browser.new_context()
            page = ctx.new_page()

            # Cold boot saves snapshot
            page.goto(base_url, wait_until="domcontentloaded")
            page.wait_for_function(
                "() => window.__PYFRONT_RUNTIME__?.lifecycle === 'ready'",
                timeout=35000,
            )
            page.wait_for_timeout(400)

            # Corrupt IndexedDB snapshot record deliberately
            page.evaluate(
                """async () => {
                    const req = indexedDB.open("pyfront-runtime-v1", 1);
                    const db = await new Promise((res) => {
                        req.onsuccess = () => res(req.result);
                    });
                    const tx = db.transaction("snapshots", "readwrite");
                    const store = tx.objectStore("snapshots");
                    const keys = await new Promise((res) => {
                        const kreq = store.getAllKeys();
                        kreq.onsuccess = () => res(kreq.result);
                    });
                    for (const k of keys) {
                        store.put(
                            { magic: "CORRUPTED", version: 99, buffer: new ArrayBuffer(16) },
                            k
                        );
                    }
                    await new Promise((res) => { tx.oncomplete = () => res(); });
                }"""
            )

            # Reload detects invalid snapshot, removes it cleanly, and boots cold without failing
            page.reload(wait_until="domcontentloaded")
            page.wait_for_function(
                "() => window.__PYFRONT_RUNTIME__?.lifecycle === 'ready'",
                timeout=35000,
            )
            diag_after_corrupt = page.evaluate("() => window.__PYFRONT_RUNTIME__.diagnostics()")
            assert diag_after_corrupt["snapshotHit"] is False

            # Simulate unexpected Worker error after ready -> auto-recovery succeeds (attempt 1)
            page.evaluate("() => window.__PYFRONT_RUNTIME__.simulateWorkerError('boom-1')")
            page.wait_for_function(
                "() => window.__PYFRONT_RUNTIME__?.lifecycle === 'ready' && "
                "window.__PYFRONT_RUNTIME__?.crashRecoveries === 1",
                timeout=35000,
            )
            page.get_by_test_id("btn-inc").click()
            page.wait_for_timeout(120)
            assert page.get_by_test_id("count-val").inner_text() == "Count: 1"

            # Consecutive crashes past maxRecoveries (2) stop looping and show failure shell
            page.evaluate("() => window.__PYFRONT_RUNTIME__.simulateWorkerError('boom-2')")
            page.wait_for_function(
                "() => window.__PYFRONT_RUNTIME__?.lifecycle === 'ready' && "
                "window.__PYFRONT_RUNTIME__?.crashRecoveries === 2",
                timeout=35000,
            )
            page.evaluate("() => window.__PYFRONT_RUNTIME__.simulateWorkerError('boom-3')")
            page.wait_for_selector("#pf-runtime-error #pf-retry-btn", timeout=10000)

            browser.close()
    finally:
        sys.modules.pop(mod_name, None)


def test_cli_profiler_smoke(tmp_path: Path) -> None:
    if resolve_pyodide_dir() is None:
        pytest.skip("Self-hosted Pyodide runtime assets missing.")
    pytest.importorskip("playwright.sync_api")

    mod_name, _ = _build_g3_e2e_app(tmp_path)
    sys.path.insert(0, str(tmp_path))
    try:
        report = profile_app(f"{mod_name}:app", include_warm=False, timeout_seconds=35.0)
        assert report["cold"]["lifecycle"] == "ready"
        assert report["cold"]["shell_visible_ms"] > 0
        assert report["cold"]["tti_ms"] > 0
        assert report["cold"]["wasm_mb"] > 0
    finally:
        sys.path.remove(str(tmp_path))
        sys.modules.pop(mod_name, None)
