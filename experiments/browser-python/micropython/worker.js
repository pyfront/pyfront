import { loadMicroPython } from "/runtime/micropython/micropython.mjs";

const tStart = performance.now();
const mp = await loadMicroPython({ url: "/runtime/micropython/micropython.wasm" });
const tInit = performance.now();

mp.registerJsModule("worker_bridge", {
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

const resp = await fetch("/micropython/src/app_worker.py");
const code = await resp.text();
await mp.runPythonAsync(code);
const tRender = performance.now();

const handleEvent = mp.globals.get("handle_event");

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
      bytes: mp._module?.HEAPU8?.buffer?.byteLength ?? 0,
    });
    return;
  }
  handleEvent(JSON.stringify(ev.data));
});
