import { loadPyodide } from "/runtime/pyodide/pyodide.mjs";

const tStart = performance.now();
const pyodide = await loadPyodide({ indexURL: "/runtime/pyodide/" });
const tInit = performance.now();

pyodide.registerJsModule("worker_bridge", {
  emit_patch: (jsonStr) => {
    self.postMessage(JSON.parse(jsonStr));
  },
  make_post_init: (sessionId, bodyStr) => ({
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Demo-Session": sessionId,
    },
    body: bodyStr,
  }),
});

const resp = await fetch("/pyodide/src/app_worker.py");
const code = await resp.text();
await pyodide.runPythonAsync(code);
const tRender = performance.now();

const handleEvent = pyodide.globals.get("handle_event");

self.postMessage({
  op: "timings",
  navToBootMs: tInit - tStart,
  bootToRenderMs: tRender - tInit,
  totalInitMs: tRender - tStart,
});

self.addEventListener("message", (ev) => {
  if (ev.data && ev.data.__bench_wasm) {
    self.postMessage({
      op: "wasm_bytes",
      bytes: pyodide._module?.HEAPU8?.buffer?.byteLength ?? 0,
    });
    return;
  }
  handleEvent(JSON.stringify(ev.data));
});
