// Internal PyFront Web Worker bootstrapper hosting Pyodide 314.0.8.
// Manages eager prefetch, IndexedDB memory-snapshot caching, and package loading.

let pyodide = null;
let pyBootstrap = null;
let handleDomEvent = null;
let handleCanvasEvent = null;
let handleSvgEvent = null;
let handleView3DEvent = null;
let handleApiResult = null;
let handleApiBinaryResult = null;
let handleApiEvent = null;
let handlePopstate = null;
let getRuntimeInfoJson = null;

let prefetched = null;

const IDB_NAME = "pyfront-runtime-v1";
const IDB_STORE = "snapshots";
const SNAP_MAGIC = "PF_SNAP_V1";
const SNAP_SCHEMA_VERSION = 1;

function destroyProxies() {
  for (const proxy of [
    pyBootstrap,
    handleDomEvent,
    handleCanvasEvent,
    handleSvgEvent,
    handleView3DEvent,
    handleApiResult,
    handleApiBinaryResult,
    handleApiEvent,
    handlePopstate,
    getRuntimeInfoJson,
  ]) {
    if (proxy && typeof proxy.destroy === "function") {
      try {
        proxy.destroy();
      } catch {
        // Ignore proxy teardown errors during recovery.
      }
    }
  }
  pyBootstrap = null;
  handleDomEvent = null;
  handleCanvasEvent = null;
  handleSvgEvent = null;
  handleView3DEvent = null;
  handleApiResult = null;
  handleApiBinaryResult = null;
  handleApiEvent = null;
  handlePopstate = null;
  getRuntimeInfoJson = null;
}

function postStatus(state, detail = "") {
  self.postMessage({ type: "lifecycle", state, detail });
}

function openSnapshotDb() {
  return new Promise((resolve, reject) => {
    if (typeof indexedDB === "undefined") {
      reject(new Error("IndexedDB unavailable"));
      return;
    }
    const req = indexedDB.open(IDB_NAME, 1);
    req.onupgradeneeded = () => {
      const db = req.result;
      if (!db.objectStoreNames.contains(IDB_STORE)) {
        db.createObjectStore(IDB_STORE);
      }
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error || new Error("IndexedDB open error"));
  });
}

function validateSnapshotRecord(record, expectedHash) {
  if (!record || typeof record !== "object") return null;
  if (record.magic !== SNAP_MAGIC || record.version !== SNAP_SCHEMA_VERSION) return null;
  if (expectedHash && record.runtimeHash !== expectedHash) return null;
  const buf = record.buffer;
  const isBinary = buf instanceof ArrayBuffer || ArrayBuffer.isView(buf);
  if (!isBinary) return null;
  if (buf.byteLength !== record.byteLength || buf.byteLength < 1024) return null;
  return buf;
}

async function readCachedSnapshot(key, expectedHash) {
  try {
    const db = await openSnapshotDb();
    const record = await new Promise((resolve) => {
      const tx = db.transaction(IDB_STORE, "readonly");
      const req = tx.objectStore(IDB_STORE).get(key);
      req.onsuccess = () => resolve(req.result || null);
      req.onerror = () => resolve(null);
    });
    if (!record) return null;
    const valid = validateSnapshotRecord(record, expectedHash);
    if (!valid) {
      await deleteCachedSnapshot(key);
      return null;
    }
    return valid;
  } catch {
    return null;
  }
}

async function pruneOldSnapshots(db, keepKey) {
  try {
    await new Promise((resolve) => {
      const tx = db.transaction(IDB_STORE, "readwrite");
      const store = tx.objectStore(IDB_STORE);
      const keysReq = store.getAllKeys();
      keysReq.onsuccess = () => {
        for (const k of keysReq.result || []) {
          if (k !== keepKey) store.delete(k);
        }
      };
      tx.oncomplete = () => resolve();
      tx.onerror = () => resolve();
    });
  } catch {
    // Ignore eviction errors.
  }
}

async function writeCachedSnapshot(key, runtimeHash, buffer) {
  const payload = {
    magic: SNAP_MAGIC,
    version: SNAP_SCHEMA_VERSION,
    runtimeHash,
    byteLength: buffer.byteLength,
    buffer,
  };
  try {
    const db = await openSnapshotDb();
    const putOnce = () =>
      new Promise((resolve, reject) => {
        const tx = db.transaction(IDB_STORE, "readwrite");
        tx.objectStore(IDB_STORE).put(payload, key);
        tx.oncomplete = () => resolve();
        tx.onerror = () => reject(tx.error || new Error("IndexedDB write error"));
      });
    try {
      await putOnce();
    } catch (err) {
      const name = err && typeof err === "object" ? err.name : "";
      if (name === "QuotaExceededError") {
        await pruneOldSnapshots(db, key);
        await putOnce().catch(() => {});
      }
    }
  } catch {
    // Ignore IDB quota / private-browsing storage errors.
  }
}

async function deleteCachedSnapshot(key) {
  try {
    const db = await openSnapshotDb();
    await new Promise((resolve) => {
      const tx = db.transaction(IDB_STORE, "readwrite");
      tx.objectStore(IDB_STORE).delete(key);
      tx.oncomplete = () => resolve();
      tx.onerror = () => resolve();
    });
  } catch {
    // Ignore cleanup errors.
  }
}

function writeFilesToMemfs(files) {
  const appDir = "/app";
  pyodide.FS.mkdirTree(`${appDir}/pyfront`);
  for (const [relPath, source] of Object.entries(files || {})) {
    const fullPath = `${appDir}/${relPath}`;
    const parentDir = fullPath.slice(0, fullPath.lastIndexOf("/"));
    pyodide.FS.mkdirTree(parentDir);
    pyodide.FS.writeFile(fullPath, source, { encoding: "utf8" });
  }
}

function startPrefetch(pyodideBaseUrl, clientBundleUrl) {
  if (prefetched && prefetched.pyodideBaseUrl === pyodideBaseUrl) {
    return prefetched;
  }
  const sep = clientBundleUrl.includes("?") ? "&" : "?";
  prefetched = {
    pyodideBaseUrl,
    pyodidePromise: import(`${pyodideBaseUrl}/pyodide.mjs`),
    bundlePromise: fetch(`${clientBundleUrl}${sep}split=1`, {
      headers: { Accept: "application/json" },
    }).then((r) => {
      if (!r.ok) throw new Error(`Failed to fetch Python client bundle (HTTP ${r.status})`);
      return r.json();
    }),
  };
  return prefetched;
}

async function initWorker(config) {
  destroyProxies();
  const tStart = performance.now();
  try {
    postStatus("downloading", `Loading Pyodide ${config.pyodideVersion}`);
    const pf = startPrefetch(config.pyodideBaseUrl, config.clientBundleUrl);

    const [pyodideModule, bundle] = await Promise.all([pf.pyodidePromise, pf.bundlePromise]);
    const tDownload = performance.now();

    const defaultLock = {
      info: {
        abi_version: "2026_0",
        arch: "wasm32",
        platform: "emscripten_5_0_3",
        python: "3.14.2",
      },
      packages: {},
    };
    const lockContents = bundle.lock_contents || defaultLock;
    const rawPkgBase = bundle.package_base_url || `${config.pyodideBaseUrl}/`;
    const packageBaseUrl = rawPkgBase.startsWith("/")
      ? `${new URL(config.pyodideBaseUrl).origin}${rawPkgBase}`
      : rawPkgBase;
    const preloadPackages = Array.isArray(bundle.preload_packages) ? bundle.preload_packages : [];
    const canSnapshot = bundle.snapshot_cache !== false && config.allowSnapshot !== false;
    const rtHash = bundle.runtime_hash || "rt";
    const snapKey = `${config.pyodideVersion}:${rtHash}`;

    let snapshotHit = false;
    let tMemfs = tDownload;
    let tPyimport = tDownload;
    let tPyodideReady = tDownload;

    if (canSnapshot) {
      const cachedSnap = await readCachedSnapshot(snapKey, rtHash);
      if (cachedSnap) {
        postStatus("restoring_snapshot", "Restoring cached CPython snapshot");
        try {
          pyodide = await pyodideModule.loadPyodide({
            indexURL: `${config.pyodideBaseUrl}/`,
            packageBaseUrl,
            checkAPIVersion: false,
            lockFileContents: lockContents,
            _loadSnapshot: cachedSnap,
          });
          snapshotHit = true;
          tPyodideReady = performance.now();
        } catch (err) {
          console.warn("[PyFront] Snapshot restore failed, falling back:", err);
          await deleteCachedSnapshot(snapKey);
          pyodide = null;
        }
      }
    }

    if (!snapshotHit) {
      postStatus("initializing", "Starting CPython WebAssembly runtime");
      pyodide = await pyodideModule.loadPyodide({
        indexURL: `${config.pyodideBaseUrl}/`,
        packageBaseUrl,
        lockFileContents: lockContents,
        _makeSnapshot: canSnapshot,
      });
      tPyodideReady = performance.now();

      const rtFiles = bundle.runtime_files || bundle.files;
      writeFilesToMemfs(rtFiles);
      tMemfs = performance.now();

      pyodide.runPython(`
import sys
if "/app" not in sys.path:
    sys.path.insert(0, "/app")
import pyfront.bootstrap
`);
      tPyimport = performance.now();

      if (canSnapshot) {
        try {
          const snap = pyodide.makeMemorySnapshot();
          void writeCachedSnapshot(snapKey, rtHash, snap);
        } catch (err) {
          console.warn("[PyFront] Snapshot creation skipped:", err);
        }
      }
    }

    if (preloadPackages.length > 0) {
      await pyodide.loadPackage(preloadPackages);
      for (const pkgName of preloadPackages) {
        if (!pyodide.loadedPackages || !(pkgName in pyodide.loadedPackages)) {
          throw new Error(
            `Failed to install client dependency '${pkgName}' from ${packageBaseUrl}. Verify SHA-256 and run \`pyfront deps fetch\`.`,
          );
        }
      }
    }

    // Always populate JS MEMFS with runtime + user Python files so lazy imports
    // (PEP 562 submodules like pyfront.router / pyfront.context) exist on snapshot restores too.
    const rtFiles = bundle.runtime_files || bundle.files;
    if (snapshotHit) {
      writeFilesToMemfs(rtFiles);
    }
    const userFiles = bundle.user_files || bundle.files;
    if (bundle.user_files) {
      writeFilesToMemfs(userFiles);
    } else if (snapshotHit) {
      writeFilesToMemfs(bundle.files);
    }
    pyodide.runPython(`
import importlib, sys
if "/app" not in sys.path:
    sys.path.insert(0, "/app")
importlib.invalidate_caches()
`);
    if (snapshotHit) {
      tMemfs = performance.now();
    }

    pyBootstrap = pyodide.pyimport("pyfront.bootstrap");
    if (snapshotHit) {
      tPyimport = performance.now();
    }

    handleDomEvent = pyBootstrap.handle_dom_event;
    handleCanvasEvent = pyBootstrap.handle_canvas_event;
    handleSvgEvent = pyBootstrap.handle_svg_event;
    handleView3DEvent = pyBootstrap.handle_view3d_event;
    handleApiResult = pyBootstrap.handle_api_result;
    handleApiBinaryResult = pyBootstrap.handle_api_binary_result;
    handleApiEvent = pyBootstrap.handle_api_event;
    handlePopstate = pyBootstrap.handle_popstate;
    getRuntimeInfoJson = pyBootstrap.get_runtime_info_json;

    const timings = {
      downloadModuleMs: tDownload - tStart,
      pyodideBootMs: tPyodideReady - tDownload,
      memfsWriteMs: tMemfs - tPyodideReady,
      pyimportMs: tPyimport - tMemfs,
      snapshotHit,
    };

    postStatus("loading_application", "Mounting Python application");

    const infoJson = pyBootstrap.mount_app_json(
      bundle.entry_module,
      bundle.entry_fn,
      JSON.stringify({
        path: config.path,
        theme: config.theme,
        debug: Boolean(config.debug),
        rpc_ws_url: config.rpcWsUrl,
        initial_storage: config.initialStorage || {},
        pyodide_version: config.pyodideVersion,
        snapshot_hit: snapshotHit,
        preloaded_packages: preloadPackages,
        timings,
      }),
      (opsJson) => {
        self.postMessage({
          type: "patches",
          ops: JSON.parse(opsJson),
          info: JSON.parse(getRuntimeInfoJson()),
        });
      },
      (reqJson) => {
        self.postMessage({ type: "api_call", payload: JSON.parse(reqJson) });
      },
      (reqId, ns, method, metaJson, uint8View) => {
        const meta = JSON.parse(metaJson);
        const bytes = uint8View ? uint8View.toJs({ create_py_proxies: false }) : new Uint8Array(0);
        if (uint8View && typeof uint8View.destroy === "function") uint8View.destroy();
        const ab = bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength);
        self.postMessage(
          { type: "api_call", payload: { req_id: reqId, ns, method, args: meta }, binary: ab },
          [ab],
        );
      },
    );

    const tMounted = performance.now();
    self.postMessage({
      type: "ready",
      info: JSON.parse(infoJson),
      timings: {
        ...timings,
        appMountMs: tMounted - tPyimport,
        totalWorkerInitMs: tMounted - tStart,
      },
    });
  } catch (err) {
    postStatus("failed", err instanceof Error ? err.message : String(err));
  }
}

self.addEventListener("message", (ev) => {
  const msg = ev.data;
  if (!msg || typeof msg !== "object") return;
  if (msg.type === "prefetch") {
    if (msg.pyodideBaseUrl && msg.clientBundleUrl) {
      startPrefetch(msg.pyodideBaseUrl, msg.clientBundleUrl);
    }
  } else if (msg.type === "init") {
    void initWorker(msg.config);
  } else if (msg.type === "dom_event" && handleDomEvent) {
    handleDomEvent(JSON.stringify(msg.payload));
  } else if (msg.type === "canvas_event" && handleCanvasEvent) {
    handleCanvasEvent(JSON.stringify(msg.payload));
  } else if (msg.type === "svg_event" && handleSvgEvent) {
    handleSvgEvent(JSON.stringify(msg.payload));
  } else if (msg.type === "view3d_event" && handleView3DEvent) {
    handleView3DEvent(JSON.stringify(msg.payload));
  } else if (msg.type === "popstate" && handlePopstate) {
    handlePopstate(String(msg.path || "/"));
  } else if (msg.type === "api_result") {
    if (msg.binary instanceof ArrayBuffer && handleApiBinaryResult) {
      handleApiBinaryResult(
        String(msg.payload?.req_id || ""),
        new Uint8Array(msg.binary),
        msg.payload?.error ? String(msg.payload.error) : "",
      );
    } else if (handleApiResult) {
      handleApiResult(JSON.stringify(msg.payload));
    }
  } else if (msg.type === "api_event" && handleApiEvent) {
    handleApiEvent(JSON.stringify(msg.payload));
  } else if (msg.type === "get_telemetry") {
    self.postMessage({
      type: "telemetry",
      reqId: msg.reqId,
      wasmBytes: pyodide?._module?.HEAPU8?.buffer?.byteLength ?? 0,
      info: getRuntimeInfoJson ? JSON.parse(getRuntimeInfoJson()) : null,
    });
  }
});
