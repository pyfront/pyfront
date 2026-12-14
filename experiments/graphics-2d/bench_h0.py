"""Isolated H0 prototype benchmark comparing Canvas FFI, Binary Buffer, OffscreenCanvas, and SVG DOM.

Runs inside real Chromium with self-hosted Pyodide 314.0.8 Worker without modifying PyFront core.
"""

from __future__ import annotations

import json
import socket
import threading
import time
from pathlib import Path
from typing import Any

import httpx
import uvicorn
from playwright.sync_api import sync_playwright
from starlette.applications import Starlette
from starlette.responses import HTMLResponse, Response
from starlette.routing import Route

from pyfront.browser_runtime.assets import PYODIDE_VERSION, resolve_pyodide_dir

ROOT = Path(__file__).resolve().parents[2]
RESULTS_PATH = Path(__file__).resolve().parent / "h0_benchmark_results.json"

WORKER_JS = r"""
let pyodide = null;

self.addEventListener("message", async (ev) => {
  const msg = ev.data;
  if (msg.type === "init") {
    const mod = await import(`${msg.pyodideBaseUrl}/pyodide.mjs`);
    pyodide = await mod.loadPyodide({ indexURL: `${msg.pyodideBaseUrl}/` });
    await pyodide.runPythonAsync(`
import struct, math

def make_scene_ops(n: int):
    # Pack [type(1=rect), x, y, w, h, color_idx] into Float32Array-ready bytes (6 floats = 24 bytes/shape)
    buf = bytearray(n * 24)
    pack = struct.Struct("<6f").pack_into
    for i in range(n):
        x = float((i * 17) % 760)
        y = float((i * 31) % 460)
        pack(buf, i * 24, 1.0, x, y, 12.0, 12.0, float(i % 4))
    return bytes(buf)

def mutate_scene_ops(buf_bytes: bytes, k: int, offset: float):
    ba = bytearray(buf_bytes)
    pack = struct.Struct("<f").pack_into
    for i in range(k):
        pack(ba, i * 24 + 4, float(((i * 17) + offset) % 760))
    return bytes(ba)

def make_svg_nodes(n: int):
    return [{"id": f"s{i}", "x": (i * 17) % 760, "y": (i * 31) % 460, "w": 12, "h": 12, "c": i % 4} for i in range(n)]
`);
    self.postMessage({ type: "ready" });
    return;
  }

  if (msg.type === "run_offscreen_ffi") {
    const off = msg.canvas;
    const ctx = off.getContext("2d");
    const t0 = performance.now();
    pyodide.globals.set("_ctx", ctx);
    pyodide.runPython(`
_ctx.clearRect(0, 0, 800, 500)
palette = ["#8B5CF6", "#22C55E", "#38BDF8", "#F59E0B"]
for i in range(${Number(msg.count)}):
    _ctx.fillStyle = palette[i % 4]
    _ctx.fillRect((i * 17) % 760, (i * 31) % 460, 12, 12)
`);
    const ms = performance.now() - t0;
    self.postMessage({ type: "ffi_done", ms });
    return;
  }

  if (msg.type === "pack_binary") {
    const t0 = performance.now();
    const proxy = pyodide.globals.get("make_scene_ops")(msg.count);
    const bytes = proxy.toJs({ create_py_proxies: false });
    proxy.destroy();
    const ab = bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength);
    const pyMs = performance.now() - t0;
    self.postMessage({ type: "binary_packed", pyMs, byteLength: ab.byteLength, buffer: ab }, [ab]);
    return;
  }

  if (msg.type === "pack_svg") {
    const t0 = performance.now();
    const jsonStr = pyodide.runPython(`import json; json.dumps(make_svg_nodes(${Number(msg.count)}))`);
    const pyMs = performance.now() - t0;
    self.postMessage({ type: "svg_packed", pyMs, jsonStr });
  }
});
"""

HTML_PAGE = r"""<!doctype html>
<html>
<head><meta charset="utf-8"><title>H0 Graphics Benchmark</title></head>
<body>
  <canvas id="c-main" width="800" height="500"></canvas>
  <canvas id="c-off" width="800" height="500"></canvas>
  <svg id="s-dom" width="800" height="500" viewBox="0 0 800 500"></svg>
  <script type="module">
    const PALETTE = ["#8B5CF6", "#22C55E", "#38BDF8", "#F59E0B"];
    const worker = new Worker("/worker.js", { type: "module" });
    let pendingResolve = null;

    worker.addEventListener("message", (ev) => {
      const m = ev.data;
      if (m.type === "ready") {
        window.__H0_READY__ = true;
      } else if (pendingResolve) {
        const res = pendingResolve;
        pendingResolve = null;
        res(m);
      }
    });

    worker.postMessage({
      type: "init",
      pyodideBaseUrl: `${window.location.origin}/pyodide`,
    });

    function callWorker(msg, xfer = []) {
      return new Promise((resolve) => {
        pendingResolve = resolve;
        worker.postMessage(msg, xfer);
      });
    }

    const cMain = document.getElementById("c-main");
    const ctxMain = cMain.getContext("2d");
    const cOff = document.getElementById("c-off");
    const offTransferred = cOff.transferControlToOffscreen();
    let offUsed = false;

    window.__H0_BENCH__ = {
      async runOffscreenFFI(n) {
        if (!offUsed) {
          offUsed = true;
          return await callWorker({ type: "run_offscreen_ffi", count: n, canvas: offTransferred }, [offTransferred]);
        }
        return { ms: null, note: "transferControlToOffscreen single-transfer demo" };
      },
      async runBinaryCanvas(n) {
        const tTotal0 = performance.now();
        const res = await callWorker({ type: "pack_binary", count: n });
        const tDraw0 = performance.now();
        const f32 = new Float32Array(res.buffer);
        ctxMain.clearRect(0, 0, 800, 500);
        for (let colorIdx = 0; colorIdx < 4; colorIdx++) {
          ctxMain.fillStyle = PALETTE[colorIdx];
          ctxMain.beginPath();
          for (let i = 0; i < f32.length; i += 6) {
            if (f32[i + 5] === colorIdx) {
              ctxMain.rect(f32[i + 1], f32[i + 2], f32[i + 3], f32[i + 4]);
            }
          }
          ctxMain.fill();
        }
        const drawMs = performance.now() - tDraw0;
        const totalMs = performance.now() - tTotal0;
        return { pyMs: res.pyMs, drawMs, totalMs, byteLength: res.byteLength };
      },
      async runSvgDom(n) {
        const tTotal0 = performance.now();
        const res = await callWorker({ type: "pack_svg", count: n });
        const items = JSON.parse(res.jsonStr);
        const tDom0 = performance.now();
        const svg = document.getElementById("s-dom");
        svg.textContent = "";
        const frag = document.createDocumentFragment();
        const ns = "http://www.w3.org/2000/svg";
        for (const it of items) {
          const r = document.createElementNS(ns, "rect");
          r.setAttribute("x", String(it.x));
          r.setAttribute("y", String(it.y));
          r.setAttribute("width", String(it.w));
          r.setAttribute("height", String(it.h));
          r.setAttribute("fill", PALETTE[it.c]);
          frag.appendChild(r);
        }
        svg.appendChild(frag);
        // Force style/layout measurement once for honest render cost
        void svg.getBoundingClientRect();
        const domMs = performance.now() - tDom0;
        const totalMs = performance.now() - tTotal0;
        return { pyMs: res.pyMs, domMs, totalMs, nodes: items.length };
      },
      async runSvgTargetedUpdate(n, mutateCount) {
        const svg = document.getElementById("s-dom");
        const rects = svg.querySelectorAll("rect");
        const t0 = performance.now();
        for (let i = 0; i < Math.min(mutateCount, rects.length); i++) {
          rects[i].setAttribute("x", String(((i * 17) + 45) % 760));
        }
        void svg.getBoundingClientRect();
        return { updateMs: performance.now() - t0, totalNodes: rects.length, mutated: mutateCount };
      },
      runJsRafAnimation(frames = 20) {
        return new Promise((resolve) => {
          const start = performance.now();
          let count = 0;
          function tick() {
            count += 1;
            ctxMain.clearRect(0, 0, 800, 500);
            ctxMain.fillStyle = "#8B5CF6";
            ctxMain.fillRect((count * 8) % 700, 120, 80, 80);
            if (count >= frames) {
              const total = performance.now() - start;
              resolve({ frames, totalMs: total, avgFrameMs: total / frames });
            } else {
              requestAnimationFrame(tick);
            }
          }
          requestAnimationFrame(tick);
        });
      },
    };
  </script>
</body>
</html>
"""


def _build_proto_asgi(pyodide_dir: Path) -> Starlette:
    async def index(_req):
        return HTMLResponse(HTML_PAGE)

    async def worker(_req):
        return Response(WORKER_JS, media_type="application/javascript; charset=utf-8")

    async def serve_pyodide(req):
        rel = str(req.path_params.get("path", "")).strip("/")
        target = (pyodide_dir / rel).resolve()
        if not target.is_relative_to(pyodide_dir) or not target.is_file():
            return Response("Not Found", status_code=404)
        ctype = (
            "application/javascript; charset=utf-8"
            if rel.endswith((".mjs", ".js"))
            else ("application/wasm" if rel.endswith(".wasm") else "application/octet-stream")
        )
        return Response(target.read_bytes(), media_type=ctype)

    return Starlette(
        routes=[
            Route("/", index),
            Route("/worker.js", worker),
            Route("/pyodide/{path:path}", serve_pyodide),
        ]
    )


def main() -> None:
    pdir = resolve_pyodide_dir()
    assert pdir is not None, f"Pyodide {PYODIDE_VERSION} required"
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = int(s.getsockname()[1])
    srv = uvicorn.Server(uvicorn.Config(_build_proto_asgi(pdir), host="127.0.0.1", port=port, log_level="error"))
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{port}"
    while True:
        try:
            if httpx.get(base, timeout=0.5).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.05)

    try:
        with sync_playwright() as p:
            b = p.chromium.launch(headless=True)
            page = b.new_page()
            page.goto(base, wait_until="domcontentloaded")
            page.wait_for_function("() => window.__H0_READY__ === true", timeout=40000)

            ffi_1k = page.evaluate("() => window.__H0_BENCH__.runOffscreenFFI(1000)")
            canvas_results: dict[str, Any] = {}
            for count in (100, 1_000, 10_000, 50_000):
                canvas_results[str(count)] = page.evaluate(
                    f"() => window.__H0_BENCH__.runBinaryCanvas({count})"
                )

            svg_results: dict[str, Any] = {}
            for count in (100, 1_000, 10_000):
                res = page.evaluate(f"() => window.__H0_BENCH__.runSvgDom({count})")
                upd = page.evaluate(f"() => window.__H0_BENCH__.runSvgTargetedUpdate({count}, 100)")
                res["targeted_update_100"] = upd
                svg_results[str(count)] = res

            raf_res = page.evaluate("() => window.__H0_BENCH__.runJsRafAnimation(20)")
            out = {
                "offscreen_pyodide_ffi_1000": ffi_1k,
                "canvas_binary_batch": canvas_results,
                "svg_dom": svg_results,
                "raf_animation": raf_res,
            }
            RESULTS_PATH.write_text(json.dumps(out, indent=2), encoding="utf-8")
            print(json.dumps(out, indent=2))
            b.close()
    finally:
        srv.should_exit = True
        t.join(timeout=5)


if __name__ == "__main__":
    main()
