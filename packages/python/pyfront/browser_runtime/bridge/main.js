// Internal PyFront Main-Thread DOM Patcher, Event Delegator, and Lifecycle Manager.
// Application developers write Python; this bridge handles DOM & browser APIs only.

const UNSAFE_CSS_RE = /(javascript:|expression\s*\(|behavior\s*:|@import|<\/style)/i;
const THEME_STORAGE_KEY = "pyfront-theme";

let canvasMod = null;
let canvasModPromise = null;
let svgMod = null;
let svgModPromise = null;
let graphics3dMod = null;
let graphics3dModPromise = null;
const earlyView3DBinary = new Map(); // viewId -> { buffers, textures, instances, gltfs }
let workerStartCount = 0;
let runtimeStartPromise = null;
let runtimeReject = null;
let runtimeGeneration = 0;
let swReadyPromise = null;
const runtimeSubscribers = new Set();

function loadCanvasModule() {
  if (canvasMod) return Promise.resolve(canvasMod);
  if (!canvasModPromise) {
    canvasModPromise = import("/_pyfront/bridge/canvas.js").then((m) => {
      canvasMod = m;
      return m;
    });
  }
  return canvasModPromise;
}

function forwardCanvasEvent(nodeId, event) {
  state.worker?.postMessage({
    type: "canvas_event",
    payload: { node_id: nodeId, event },
  });
}

function loadSvgModule() {
  if (svgMod) return Promise.resolve(svgMod);
  if (!svgModPromise) {
    svgModPromise = import("/_pyfront/bridge/svg.js").then((m) => {
      svgMod = m;
      return m;
    });
  }
  return svgModPromise;
}

function forwardSvgEvent(nodeId, event) {
  state.worker?.postMessage({
    type: "svg_event",
    payload: { node_id: nodeId, event },
  });
}

function loadGraphics3DModule() {
  if (graphics3dMod) return Promise.resolve(graphics3dMod);
  if (!graphics3dModPromise) {
    graphics3dModPromise = import("/_pyfront/bridge/graphics3d.js").then((m) => {
      graphics3dMod = m;
      return m;
    });
  }
  return graphics3dModPromise;
}

function forwardView3DEvent(nodeId, event) {
  state.worker?.postMessage({
    type: "view3d_event",
    payload: { node_id: nodeId, event },
  });
}

const state = {
  lifecycle: "not_started", // not_started | downloading | restoring_snapshot | initializing | loading_application | ready | recovering | failed
  worker: null,
  bootstrapData: null,
  nodeMap: new Map(), // nodeId -> DOM Node
  eventMap: new Map(), // nodeId -> { click?: handlerId, input?: handlerId, change?: handlerId, drop?: handlerId }
  fileStore: new Map(), // fileId -> File
  fileSeq: 0,
  objectUrls: new Set(),
  observers: new Map(), // subId -> { nodeId?, disconnect }
  pendingOps: [],
  rafScheduled: false,
  mounted: false,
  wasReadyOnce: false,
  crashRecoveries: 0,
  maxRecoveries: 2,
  lastError: null,
  patchCount: 0,
  workerMsgCount: 0,
  timings: {},
  info: null,
  pendingTelemetry: new Map(),
  telemetrySeq: 0,
};

function resolveTargetElement(targetId) {
  const byNode = state.nodeMap.get(targetId);
  if (byNode) return byNode;
  if (typeof CSS !== "undefined" && typeof CSS.escape === "function") {
    return document.querySelector(`[data-testid="${CSS.escape(String(targetId))}"]`);
  }
  return document.querySelector(`[data-testid="${String(targetId).replace(/"/g, '\\"')}"]`);
}

function registerFile(file) {
  state.fileSeq += 1;
  const fid = `f_${state.fileSeq}`;
  state.fileStore.set(fid, file);
  return {
    id: fid,
    name: file.name || "file",
    size: Number(file.size || 0),
    mime_type: file.type || "application/octet-stream",
  };
}

function cleanupNodeObservers(nodeId) {
  for (const [subId, entry] of state.observers.entries()) {
    if (entry.nodeId === nodeId) {
      try { entry.disconnect(); } catch {}
      state.observers.delete(subId);
    }
  }
}

function cleanupAllResources() {
  for (const entry of state.observers.values()) {
    try { entry.disconnect(); } catch {}
  }
  state.observers.clear();
  for (const url of state.objectUrls) {
    try { URL.revokeObjectURL(url); } catch {}
  }
  state.objectUrls.clear();
  state.fileStore.clear();
}

function readShellConfig() {
  const meta = (name, fallback = "") =>
    document.querySelector(`meta[name="${name}"]`)?.getAttribute("content") || fallback;
  return {
    bootstrapUrl: meta("pf-bootstrap", "/_pyfront/bootstrap"),
    pyodideUrl: meta("pf-pyodide-url", ""),
    pyodideVersion: meta("pf-pyodide-version", ""),
    clientBundleUrl: meta("pf-client-bundle", "/_pyfront/client/bundle.json"),
    loadingTitle: meta("pf-loading-title", "Loading PyFront..."),
    loadingMessage: meta("pf-loading-message", "Starting Python WebAssembly runtime..."),
    backgroundStart: meta("pf-background-start", "true") !== "false",
    serviceWorker: meta("pf-service-worker", "true") !== "false",
  };
}

function normalizeLifecycle(raw) {
  if (!raw || raw === "not_started" || raw === "not_initialized") return "not_started";
  if (raw === "downloading") return "downloading";
  if (
    raw === "restoring_snapshot" ||
    raw === "initializing" ||
    raw === "loading_application" ||
    raw === "recovering"
  ) return "initializing";
  if (raw === "ready") return "ready";
  if (raw === "failed") return "failed";
  return "initializing";
}

async function registerRuntimeServiceWorker(cfg) {
  if (!cfg.serviceWorker || !("serviceWorker" in navigator)) return;
  if (swReadyPromise) return swReadyPromise;
  swReadyPromise = (async () => {
    try {
      await navigator.serviceWorker.register("/sw.js", { scope: "/" });
      await Promise.race([
        navigator.serviceWorker.ready,
        new Promise((resolve) => window.setTimeout(resolve, 400)),
      ]);
    } catch (err) {
      console.info("[PyFront] Runtime Service Worker unavailable; using HTTP/IDB caching.", err);
    }
  })();
  return swReadyPromise;
}

function setLifecycle(next, detail = "") {
  state.lifecycle = next;
  const normalized = normalizeLifecycle(next);
  const eventDetail = { state: normalized, rawState: next, detail: detail || "" };
  window.dispatchEvent(new CustomEvent("pyfront:lifecycle", { detail: eventDetail }));
  for (const subscriber of runtimeSubscribers) {
    try {
      subscriber(eventDetail);
    } catch (err) {
      console.warn("[PyFront] Runtime lifecycle subscriber failed:", err);
    }
  }
  const statusEl = document.getElementById("pf-lifecycle-status");
  if (statusEl) {
    statusEl.textContent = detail ? `${next}: ${detail}` : next;
  }
  const badge = document.getElementById("pf-lifecycle-badge");
  if (badge) {
    badge.dataset.state = next;
  }
}

function renderLoadingShell(cfg, detail = "") {
  const root = document.getElementById("pf-root");
  if (!root || state.mounted || cfg.backgroundStart) return;
  root.innerHTML = "";
  const card = document.createElement("div");
  card.id = "pf-shell-loader";
  card.className = "pf-shell-card pf-col pf-gap-md";

  const row = document.createElement("div");
  row.className = "pf-row pf-gap-md pf-align-center";
  const spinner = document.createElement("div");
  spinner.className = "pf-spinner";
  spinner.setAttribute("aria-hidden", "true");
  const title = document.createElement("h1");
  title.className = "pf-heading pf-h3";
  title.textContent = cfg.loadingTitle;
  row.append(spinner, title);

  const msg = document.createElement("p");
  msg.className = "pf-text pf-text-muted";
  msg.textContent = cfg.loadingMessage;

  const status = document.createElement("p");
  status.id = "pf-lifecycle-status";
  status.className = "pf-text pf-text-sm pf-text-muted";
  status.textContent = detail || state.lifecycle;

  card.append(row, msg, status);
  root.appendChild(card);
}

function renderFailureShell(message) {
  state.lifecycle = "failed";
  runtimeStartPromise = null;
  state.mounted = false;
  const root = document.getElementById("pf-root");
  if (!root) return;
  root.innerHTML = "";
  const card = document.createElement("div");
  card.id = "pf-runtime-error";
  card.className = "pf-shell-card pf-runtime-error pf-col pf-gap-md";
  card.setAttribute("role", "alert");

  const title = document.createElement("h1");
  title.className = "pf-heading pf-h3";
  title.textContent = "Python Runtime Failed to Initialize";

  const desc = document.createElement("p");
  desc.className = "pf-text pf-text-muted";
  desc.textContent = message;

  const retryBtn = document.createElement("button");
  retryBtn.type = "button";
  retryBtn.id = "pf-retry-btn";
  retryBtn.className = "pf-btn pf-btn-primary";
  retryBtn.textContent = "Retry Runtime";
  retryBtn.addEventListener("click", () => {
    void ensureRuntime(true).catch((err) => {
      console.error("[PyFront] Runtime retry failed:", err);
    });
  });

  card.append(title, desc, retryBtn);
  root.appendChild(card);
}

function applySafeStyle(el, styleObj) {
  if (!styleObj || typeof styleObj !== "object") return;
  for (const [prop, val] of Object.entries(styleObj)) {
    const str = String(val);
    if (!UNSAFE_CSS_RE.test(str)) {
      el.style.setProperty(prop, str);
    }
  }
}

const CONTROL_WRAPPER_TYPES = new Set(["Input", "Textarea", "Select", "Checkbox"]);

function applyProps(el, node) {
  const p = node.props || {};
  const customCls = p.class_name ? ` ${String(p.class_name)}` : "";
  if (p.test_id && !CONTROL_WRAPPER_TYPES.has(node.type)) {
    el.setAttribute("data-testid", String(p.test_id));
  }
  el.setAttribute("data-pf-id", node.id);

  switch (node.type) {
    case "Page": {
      const pad = String(p.padding || "lg");
      el.className = `pf-page pf-pad-${pad}${customCls}`;
      el.style.setProperty("--pf-page-max-width", String(p.max_width || "1120px"));
      break;
    }
    case "Container": {
      const pad = String(p.padding || "md");
      el.className = `pf-container pf-pad-${pad}${customCls}`;
      el.style.maxWidth = String(p.max_width || "1120px");
      break;
    }
    case "Card": {
      const pad = String(p.padding || "lg");
      const gap = String(p.gap || "md");
      const variant = String(p.variant || "default");
      el.className = `pf-card pf-card-${variant} pf-pad-${pad} pf-gap-${gap}${customCls}`;
      break;
    }
    case "Column": {
      el.className = `pf-col pf-gap-${p.gap || "md"} pf-align-${p.align || "stretch"} pf-justify-${p.justify || "start"}${customCls}`;
      break;
    }
    case "Row": {
      const wrap = p.wrap === false ? "pf-nowrap" : "pf-wrap";
      el.className = `pf-row pf-gap-${p.gap || "md"} pf-align-${p.align || "center"} pf-justify-${p.justify || "start"} ${wrap}${customCls}`;
      break;
    }
    case "Stack": {
      const dir = p.direction === "horizontal" ? "row" : "col";
      el.className = `pf-${dir} pf-gap-${p.gap || "md"} pf-align-${p.align || "stretch"} pf-justify-${p.justify || "start"}${customCls}`;
      break;
    }
    case "Heading": {
      const level = Number(p.level || 1);
      el.className = `pf-heading pf-h${level}${customCls}`;
      break;
    }
    case "Text": {
      const muted = p.muted ? " pf-text-muted" : "";
      el.className = `pf-text pf-text-${p.size || "md"}${muted}${customCls}`;
      break;
    }
    case "Button": {
      el.className = `pf-btn pf-btn-${p.variant || "primary"}${customCls}`;
      el.type = String(p.button_type || "button");
      el.disabled = Boolean(p.disabled);
      if (p.aria_label) el.setAttribute("aria-label", String(p.aria_label));
      else el.removeAttribute("aria-label");
      break;
    }
    case "Input": {
      updateInputField(el, node);
      break;
    }
    case "Show":
    case "Provider":
    case "ErrorBoundary":
    case "Dynamic": {
      el.className = "pf-show";
      break;
    }
    case "For": {
      el.className = `pf-for${customCls}`;
      break;
    }
    case "Form": {
      el.className = `pf-form pf-col pf-gap-${p.gap || "md"}${customCls}`;
      break;
    }
    case "Grid": {
      el.className = `pf-grid pf-gap-${p.gap || "md"}${customCls}`;
      el.style.gridTemplateColumns = String(p.columns || "repeat(2, minmax(0, 1fr))");
      break;
    }
    case "Divider": {
      const orient = p.orientation === "vertical" ? "vertical" : "horizontal";
      el.className = `pf-divider pf-divider-${orient}${customCls}`;
      el.setAttribute("role", "separator");
      el.setAttribute("aria-orientation", orient);
      el.textContent = p.label ? String(p.label) : "";
      break;
    }
    case "Badge": {
      el.className = `pf-badge pf-badge-${p.variant || "neutral"}${customCls}`;
      break;
    }
    case "Alert": {
      el.className = `pf-alert pf-alert-${p.variant || "info"}${customCls}`;
      el.setAttribute("role", "alert");
      let titleEl = el.querySelector(":scope > strong.pf-alert-title");
      const titleText = p.title ? String(p.title) : "";
      if (titleText) {
        if (!titleEl) {
          titleEl = document.createElement("strong");
          titleEl.className = "pf-alert-title";
          el.prepend(titleEl);
        }
        titleEl.textContent = titleText;
      } else if (titleEl) {
        titleEl.remove();
      }
      break;
    }
    case "Spinner": {
      el.className = `pf-spinner pf-spinner-${p.size || "md"}${customCls}`;
      el.setAttribute("role", "status");
      el.setAttribute("aria-label", String(p.label || "Loading..."));
      break;
    }
    case "Progress": {
      el.className = `pf-field${customCls}`;
      let labelEl = el.querySelector(":scope > label.pf-label");
      const labelText = p.label ? String(p.label) : "";
      if (labelText) {
        if (!labelEl) {
          labelEl = document.createElement("label");
          labelEl.className = "pf-label";
          el.prepend(labelEl);
        }
        labelEl.textContent = labelText;
      } else if (labelEl) {
        labelEl.remove();
      }
      const progEl = el.querySelector(":scope > progress.pf-progress");
      if (progEl) {
        progEl.max = Number(p.max ?? 100);
        progEl.value = Number(p.value ?? 0);
      }
      break;
    }
    case "Textarea": {
      updateTextareaField(el, node);
      break;
    }
    case "Checkbox": {
      updateCheckboxField(el, node);
      break;
    }
    case "Switch": {
      const checked = Boolean(p.checked);
      el.className = `pf-switch${checked ? " pf-switch-on" : ""}${customCls}`;
      el.disabled = Boolean(p.disabled);
      el.setAttribute("aria-checked", checked ? "true" : "false");
      const textEl = el.querySelector(":scope > span.pf-switch-label");
      if (textEl) {
        textEl.textContent = p.label ? String(p.label) : "";
        textEl.hidden = !p.label;
      }
      break;
    }
    case "Select": {
      updateSelectField(el, node);
      break;
    }
    case "ModalBackdrop": {
      el.className = "pf-modal-backdrop";
      break;
    }
    case "ModalDialog": {
      el.className = `pf-modal-dialog pf-col pf-gap-md${customCls}`;
      el.setAttribute("role", "dialog");
      el.setAttribute("aria-modal", "true");
      el.setAttribute("data-pf-modal", "true");
      if (p.title) el.setAttribute("aria-label", String(p.title));
      break;
    }
    case "ToastContainer": {
      el.className = `pf-toast-container${customCls}`;
      el.setAttribute("aria-live", "polite");
      break;
    }
    case "Table": {
      el.className = `pf-table-wrap${customCls}`;
      const tbl = el.querySelector(":scope > table.pf-table");
      if (tbl) {
        let thead = tbl.querySelector(":scope > thead");
        if (!thead) {
          thead = document.createElement("thead");
          tbl.prepend(thead);
        }
        thead.innerHTML = "";
        const tr = document.createElement("tr");
        for (const col of p.columns || []) {
          const th = document.createElement("th");
          th.scope = "col";
          th.textContent = String(col.label ?? col.key ?? "");
          tr.appendChild(th);
        }
        thead.appendChild(tr);
      }
      break;
    }
    case "TableBody": {
      el.className = "pf-tbody";
      break;
    }
    case "TableRow": {
      el.className = `pf-tr${p.clickable ? " pf-tr-clickable" : ""}`;
      break;
    }
    case "TableCell": {
      el.className = "pf-td";
      el.textContent = p.text == null ? "" : String(p.text);
      break;
    }
    case "TableEmpty": {
      el.className = "pf-tbody";
      const td = el.querySelector("td.pf-table-empty");
      if (td) {
        td.setAttribute("colspan", String(p.colspan || 1));
        td.textContent = String(p.text || "No records found.");
      }
      break;
    }
    case "Navigation": {
      el.className = `pf-nav${customCls}`;
      el.setAttribute("aria-label", String(p.label || "Primary Navigation"));
      break;
    }
    case "Sidebar": {
      el.className = `pf-sidebar pf-col pf-gap-sm${customCls}`;
      let titleEl = el.querySelector(":scope > div.pf-sidebar-title");
      const titleText = p.title ? String(p.title) : "";
      if (titleText) {
        if (!titleEl) {
          titleEl = document.createElement("div");
          titleEl.className = "pf-sidebar-title";
          el.prepend(titleEl);
        }
        titleEl.textContent = titleText;
      } else if (titleEl) {
        titleEl.remove();
      }
      break;
    }
    case "Link": {
      el.className = p.class_name ? String(p.class_name) : "pf-link";
      el.setAttribute("href", String(p.href || "/"));
      if (p.active) el.setAttribute("aria-current", "page");
      else el.removeAttribute("aria-current");
      break;
    }
    case "Transition": {
      const preset = String(p.preset || "fade");
      el.className = `pf-transition pf-anim-${preset}${customCls}`;
      el.style.setProperty("--pf-anim-ms", `${Number(p.duration_ms ?? 180)}ms`);
      break;
    }
    case "Canvas": {
      el.className = `pf-canvas${customCls}`;
      break;
    }
    case "SVG": {
      el.className = `pf-svg-wrap${customCls}`;
      break;
    }
    case "View3D": {
      el.className = `pf-view3d-host${customCls}`;
      break;
    }
    case "CustomElement": {
      if (customCls) el.className = customCls.trim();
      for (const [pk, pv] of Object.entries(p)) {
        if (
          pk === "tag" ||
          pk === "style" ||
          pk === "class_name" ||
          pk === "test_id" ||
          pk.toLowerCase().startsWith("on")
        ) {
          continue;
        }
        if (pv === null || pv === undefined || pv === false) el.removeAttribute(pk);
        else el.setAttribute(pk, pv === true ? "" : String(pv));
      }
      break;
    }
  }
  applySafeStyle(el, p.style);
}

function syncFieldMeta(wrapper, node, controlId, controlEl, baseClass) {
  const p = node.props || {};
  wrapper.className = `pf-field${p.class_name ? ` ${p.class_name}` : ""}`;
  const errorId = `${node.id}-error`;

  let labelEl = wrapper.querySelector(":scope > label.pf-label");
  const labelText = p.label ? String(p.label) : "";
  if (labelText) {
    if (!labelEl) {
      labelEl = document.createElement("label");
      labelEl.className = "pf-label";
      labelEl.setAttribute("for", controlId);
      wrapper.prepend(labelEl);
    }
    labelEl.textContent = labelText;
  } else if (labelEl) {
    labelEl.remove();
  }

  controlEl.id = controlId;
  controlEl.disabled = Boolean(p.disabled);
  if (p.test_id) controlEl.setAttribute("data-testid", String(p.test_id));
  controlEl.setAttribute("data-pf-id", node.id);

  const errText = p.error ? String(p.error) : "";
  let errEl = wrapper.querySelector(":scope > p.pf-field-error");
  if (errText) {
    controlEl.className = `${baseClass} pf-input-error`;
    controlEl.setAttribute("aria-invalid", "true");
    controlEl.setAttribute("aria-describedby", errorId);
    if (!errEl) {
      errEl = document.createElement("p");
      errEl.id = errorId;
      errEl.className = "pf-field-error";
      errEl.setAttribute("role", "alert");
      wrapper.appendChild(errEl);
    }
    errEl.textContent = errText;
  } else {
    controlEl.className = baseClass;
    controlEl.removeAttribute("aria-invalid");
    controlEl.removeAttribute("aria-describedby");
    if (errEl) errEl.remove();
  }
}

function updateInputField(wrapper, node) {
  const p = node.props || {};
  const inputEl = wrapper.querySelector(":scope > input.pf-input");
  if (!inputEl) return;
  syncFieldMeta(wrapper, node, `${node.id}-input`, inputEl, "pf-input");
  inputEl.type = String(p.input_type || "text");
  inputEl.placeholder = String(p.placeholder || "");
  if (p.min_value != null) inputEl.min = String(p.min_value);
  else inputEl.removeAttribute("min");
  if (p.max_value != null) inputEl.max = String(p.max_value);
  else inputEl.removeAttribute("max");
  if (p.step != null) inputEl.step = String(p.step);
  else inputEl.removeAttribute("step");
  const nextVal = p.value == null ? "" : String(p.value);
  if (inputEl.value !== nextVal) inputEl.value = nextVal;
}

function updateTextareaField(wrapper, node) {
  const p = node.props || {};
  const taEl = wrapper.querySelector(":scope > textarea.pf-textarea");
  if (!taEl) return;
  syncFieldMeta(wrapper, node, `${node.id}-textarea`, taEl, "pf-input pf-textarea");
  taEl.rows = Number(p.rows || 4);
  taEl.placeholder = String(p.placeholder || "");
  const nextVal = p.value == null ? "" : String(p.value);
  if (taEl.value !== nextVal) taEl.value = nextVal;
}

function updateSelectField(wrapper, node) {
  const p = node.props || {};
  const selEl = wrapper.querySelector(":scope > select.pf-select");
  if (!selEl) return;
  syncFieldMeta(wrapper, node, `${node.id}-select`, selEl, "pf-input pf-select");
  const opts = Array.isArray(p.options) ? p.options : [];
  selEl.innerHTML = "";
  for (const opt of opts) {
    const o = document.createElement("option");
    o.value = String(opt.value ?? "");
    o.textContent = String(opt.label ?? opt.value ?? "");
    selEl.appendChild(o);
  }
  const nextVal = p.value == null ? "" : String(p.value);
  if (selEl.value !== nextVal) selEl.value = nextVal;
}

function updateCheckboxField(wrapper, node) {
  const p = node.props || {};
  wrapper.className = `pf-checkbox-wrap${p.class_name ? ` ${p.class_name}` : ""}`;
  wrapper.removeAttribute("data-testid");
  const inputEl = wrapper.querySelector(":scope > input.pf-checkbox");
  const labelEl = wrapper.querySelector(":scope > span.pf-checkbox-label");
  if (inputEl) {
    inputEl.checked = Boolean(p.checked);
    inputEl.disabled = Boolean(p.disabled);
    inputEl.setAttribute("data-pf-id", node.id);
    if (p.test_id) inputEl.setAttribute("data-testid", String(p.test_id));
  }
  if (labelEl) {
    labelEl.textContent = p.label ? String(p.label) : "";
    labelEl.hidden = !p.label;
  }
}

function buildDomNode(item) {
  if (typeof item === "string") {
    return document.createTextNode(item);
  }
  if (item.type === "TextNode") {
    const txt = document.createTextNode(String(item.props?.text ?? ""));
    state.nodeMap.set(item.id, txt);
    return txt;
  }

  let el;
  let childTarget;
  switch (item.type) {
    case "Page": {
      el = document.createElement("main");
      const inner = document.createElement("div");
      inner.className = "pf-page-inner";
      el.appendChild(inner);
      childTarget = inner;
      break;
    }
    case "Card":
      el = document.createElement("section");
      childTarget = el;
      break;
    case "Heading": {
      const lvl = Math.min(6, Math.max(1, Number(item.props?.level || 1)));
      el = document.createElement(`h${lvl}`);
      childTarget = el;
      break;
    }
    case "Text": {
      const tag = item.props?.as === "span" ? "span" : item.props?.as === "code" ? "code" : "p";
      el = document.createElement(tag);
      childTarget = el;
      break;
    }
    case "Button":
      el = document.createElement("button");
      el.type = "button";
      childTarget = el;
      break;
    case "Input": {
      el = document.createElement("div");
      const inputEl = document.createElement("input");
      inputEl.className = "pf-input";
      el.appendChild(inputEl);
      childTarget = null;
      break;
    }
    case "Form": {
      el = document.createElement("form");
      el.noValidate = true;
      childTarget = el;
      break;
    }
    case "Divider": {
      el = document.createElement("div");
      childTarget = null;
      break;
    }
    case "Badge": {
      el = document.createElement("span");
      childTarget = el;
      break;
    }
    case "Alert": {
      el = document.createElement("div");
      const bodyEl = document.createElement("div");
      bodyEl.className = "pf-alert-body";
      el.appendChild(bodyEl);
      childTarget = bodyEl;
      break;
    }
    case "Progress": {
      el = document.createElement("div");
      const prog = document.createElement("progress");
      prog.className = "pf-progress";
      el.appendChild(prog);
      childTarget = null;
      break;
    }
    case "Textarea": {
      el = document.createElement("div");
      const taEl = document.createElement("textarea");
      taEl.className = "pf-input pf-textarea";
      el.appendChild(taEl);
      childTarget = null;
      break;
    }
    case "Checkbox": {
      el = document.createElement("label");
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.className = "pf-checkbox";
      const lbl = document.createElement("span");
      lbl.className = "pf-checkbox-label";
      el.append(cb, lbl);
      childTarget = null;
      break;
    }
    case "Switch": {
      el = document.createElement("button");
      el.type = "button";
      el.setAttribute("role", "switch");
      const track = document.createElement("span");
      track.className = "pf-switch-track";
      const thumb = document.createElement("span");
      thumb.className = "pf-switch-thumb";
      track.appendChild(thumb);
      const lbl = document.createElement("span");
      lbl.className = "pf-switch-label";
      el.append(track, lbl);
      childTarget = null;
      break;
    }
    case "Select": {
      el = document.createElement("div");
      const selEl = document.createElement("select");
      selEl.className = "pf-input pf-select";
      el.appendChild(selEl);
      childTarget = null;
      break;
    }
    case "Table": {
      el = document.createElement("div");
      const tbl = document.createElement("table");
      tbl.className = "pf-table";
      el.appendChild(tbl);
      childTarget = tbl;
      break;
    }
    case "TableBody": {
      el = document.createElement("tbody");
      childTarget = el;
      break;
    }
    case "TableEmpty": {
      el = document.createElement("tbody");
      const tr = document.createElement("tr");
      const td = document.createElement("td");
      td.className = "pf-table-empty";
      tr.appendChild(td);
      el.appendChild(tr);
      childTarget = null;
      break;
    }
    case "TableRow": {
      el = document.createElement("tr");
      childTarget = el;
      break;
    }
    case "TableCell": {
      el = document.createElement("td");
      childTarget = null;
      break;
    }
    case "Navigation": {
      el = document.createElement("nav");
      childTarget = el;
      break;
    }
    case "Sidebar": {
      el = document.createElement("aside");
      const bodyEl = document.createElement("div");
      bodyEl.className = "pf-sidebar-body pf-col pf-gap-xs";
      el.appendChild(bodyEl);
      childTarget = bodyEl;
      break;
    }
    case "Link": {
      el = document.createElement("a");
      childTarget = el;
      break;
    }
    case "Canvas": {
      el = document.createElement("canvas");
      el._pfPendingScene = item.props?.scene || null;
      void loadCanvasModule().then((mod) => {
        if (!state.nodeMap.has(item.id)) return;
        const ctrl = mod.attachCanvas(el, item.id, forwardCanvasEvent);
        if (el._pfPendingScene) {
          ctrl.render(el._pfPendingScene);
        }
      });
      childTarget = null;
      break;
    }
    case "SVG": {
      el = document.createElement("div");
      el._pfPendingSvg = item.props?.tree || null;
      el._pfSvgQueue = [];
      void loadSvgModule().then((mod) => {
        if (!state.nodeMap.has(item.id)) return;
        const ctrl = mod.attachSvg(el, item.id, el._pfPendingSvg, forwardSvgEvent);
        const queued = el._pfSvgQueue || [];
        el._pfSvgQueue = [];
        for (const pendingOp of queued) {
          ctrl.applyPatch(pendingOp);
        }
      });
      childTarget = null;
      break;
    }
    case "View3D": {
      el = document.createElement("div");
      el._pfPending3DSpec = item.props?.spec || null;
      el._pf3DQueue = [];
      const early = earlyView3DBinary.get(item.id);
      if (early) earlyView3DBinary.delete(item.id);
      el._pf3DPendingBuffers = early ? early.buffers : (el._pf3DPendingBuffers || []);
      el._pf3DPendingTextures = early ? early.textures : (el._pf3DPendingTextures || []);
      el._pf3DPendingInstances = early ? early.instances : (el._pf3DPendingInstances || []);
      el._pf3DPendingGltf = early ? early.gltfs : (el._pf3DPendingGltf || []);
      void loadGraphics3DModule().then((mod) => {
        if (!state.nodeMap.has(item.id)) return;
        const ctrl = mod.attachView3D(el, item.id, el._pfPending3DSpec, forwardView3DEvent);
        const bufs = el._pf3DPendingBuffers || [];
        el._pf3DPendingBuffers = [];
        for (const bufItem of bufs) {
          ctrl.uploadBinaryGeometry(bufItem.geomId, bufItem.header, bufItem.binary);
        }
        const texBufs = el._pf3DPendingTextures || [];
        el._pf3DPendingTextures = [];
        for (const texItem of texBufs) {
          ctrl.uploadBinaryTexture(texItem.texId, texItem.spec, texItem.binary);
        }
        const instBufs = el._pf3DPendingInstances || [];
        el._pf3DPendingInstances = [];
        for (const instItem of instBufs) {
          ctrl.uploadBinaryInstances(instItem.objId, instItem.header, instItem.binary);
        }
        const gltfBufs = el._pf3DPendingGltf || [];
        el._pf3DPendingGltf = [];
        for (const gItem of gltfBufs) {
          ctrl.uploadBinaryGltf(gItem.objId, gItem.binary);
        }
        const queued = el._pf3DQueue || [];
        el._pf3DQueue = [];
        if (queued.length > 0) {
          ctrl.applyOps(queued, { immediateRender: true });
        }
      });
      childTarget = null;
      break;
    }
    case "CustomElement": {
      el = document.createElement(String(item.props?.tag || "div"));
      childTarget = el;
      break;
    }
    default:
      el = document.createElement("div");
      childTarget = el;
      break;
  }

  state.nodeMap.set(item.id, el);
  el._pfNode = item;
  if (item.events && Object.keys(item.events).length > 0) {
    state.eventMap.set(item.id, item.events);
  }
  applyProps(el, item);

  if (childTarget && Array.isArray(item.children)) {
    for (const child of item.children) {
      childTarget.appendChild(buildDomNode(child));
    }
  }
  return el;
}

function purgeSubtreeMaps(domNode) {
  if (!domNode) return;
  if (domNode.nodeType === Node.ELEMENT_NODE) {
    const id = domNode.getAttribute?.("data-pf-id");
    if (id) {
      state.nodeMap.delete(id);
      state.eventMap.delete(id);
      cleanupNodeObservers(id);
      canvasMod?.disposeCanvas(id);
      svgMod?.disposeSvg(id);
      graphics3dMod?.disposeView3D(id);
    }
  }
  for (const child of domNode.childNodes || []) {
    purgeSubtreeMaps(child);
  }
}

function applySingleOp(op) {
  state.patchCount += 1;
  switch (op.op) {
    case "mount": {
      const root = document.getElementById("pf-root");
      if (!root) return;
      for (const id of state.nodeMap.keys()) {
        canvasMod?.disposeCanvas(id);
        svgMod?.disposeSvg(id);
        graphics3dMod?.disposeView3D(id);
      }
      state.nodeMap.clear();
      state.eventMap.clear();
      cleanupAllResources();
      root.innerHTML = "";
      root.appendChild(buildDomNode(op.root));
      state.mounted = true;
      return;
    }
    case "set_text": {
      const node = state.nodeMap.get(op.node_id);
      if (node) node.textContent = String(op.value ?? "");
      return;
    }
    case "set_prop": {
      const el = state.nodeMap.get(op.node_id);
      if (!el || !el._pfNode) return;
      el._pfNode.props[op.prop] = op.value;
      applyProps(el, el._pfNode);
      return;
    }
    case "replace_node": {
      const oldEl = state.nodeMap.get(op.node_id);
      if (!oldEl || !oldEl.parentNode) return;
      purgeSubtreeMaps(oldEl);
      const nextEl = buildDomNode(op.node);
      oldEl.parentNode.replaceChild(nextEl, oldEl);
      return;
    }
    case "insert_child": {
      const parentEl = state.nodeMap.get(op.parent_id);
      if (!parentEl) return;
      const nextEl = buildDomNode(op.node);
      const idx = Number(op.index ?? parentEl.childNodes.length);
      const refNode = parentEl.childNodes[idx] || null;
      parentEl.insertBefore(nextEl, refNode);
      return;
    }
    case "remove_child": {
      const targetEl = state.nodeMap.get(op.node_id);
      if (!targetEl) return;
      purgeSubtreeMaps(targetEl);
      targetEl.parentNode?.removeChild(targetEl);
      return;
    }
    case "canvas_render": {
      const targetEl = state.nodeMap.get(op.node_id);
      if (!targetEl) return;
      targetEl._pfPendingScene = op.scene;
      const ctrl = canvasMod?.getCanvasController(op.node_id);
      if (ctrl) {
        ctrl.render(op.scene);
      } else {
        void loadCanvasModule().then((mod) => {
          if (!state.nodeMap.has(op.node_id)) return;
          const c = mod.attachCanvas(targetEl, op.node_id, forwardCanvasEvent);
          c.render(targetEl._pfPendingScene);
        });
      }
      return;
    }
    case "svg_set_attr":
    case "svg_set_style":
    case "svg_set_text":
    case "svg_insert":
    case "svg_remove": {
      const ctrl = svgMod?.getSvgController(op.svg_id);
      if (ctrl) {
        ctrl.applyPatch(op);
      } else {
        const hostEl = state.nodeMap.get(op.svg_id);
        if (hostEl) {
          hostEl._pfSvgQueue = hostEl._pfSvgQueue || [];
          hostEl._pfSvgQueue.push(op);
        }
      }
      return;
    }
    case "view3d_ops": {
      const ctrl = graphics3dMod?.getView3DController(op.view_id);
      if (ctrl) {
        ctrl.applyOps(op.ops || [], { immediateRender: true });
      } else {
        const hostEl = state.nodeMap.get(op.view_id);
        if (hostEl) {
          hostEl._pf3DQueue = hostEl._pf3DQueue || [];
          hostEl._pf3DQueue.push(...(op.ops || []));
        }
      }
      return;
    }
    case "runtime_error": {
      state.lastError = op;
      let banner = document.getElementById("pf-runtime-banner");
      if (!banner) {
        banner = document.createElement("div");
        banner.id = "pf-runtime-banner";
        banner.className = "pf-shell-card pf-runtime-error pf-col pf-gap-xs";
        banner.setAttribute("role", "alert");
        document.getElementById("pf-root")?.prepend(banner);
      }
      banner.innerHTML = "";
      const summary = document.createElement("strong");
      summary.textContent = String(op.message || "Python runtime error");
      banner.appendChild(summary);
      if (op.filename || op.context) {
        const meta = document.createElement("div");
        meta.className = "pf-text pf-text-sm pf-text-muted";
        const loc = op.filename ? `${op.filename}:${op.lineno || "?"}` : "";
        const ctx = [op.context, op.event_name].filter(Boolean).join("/");
        meta.textContent = [loc, ctx].filter(Boolean).join(" — ");
        banner.appendChild(meta);
      }
      if (op.traceback) {
        const pre = document.createElement("pre");
        pre.className = "pf-traceback";
        pre.textContent = String(op.traceback);
        banner.appendChild(pre);
      }
      return;
    }
  }
}

function flushPendingOps() {
  state.rafScheduled = false;
  const ops = state.pendingOps.splice(0, state.pendingOps.length);
  for (const op of ops) {
    applySingleOp(op);
  }
}

function enqueueOps(ops) {
  state.pendingOps.push(...ops);
  if (!state.rafScheduled) {
    state.rafScheduled = true;
    requestAnimationFrame(flushPendingOps);
  }
}

function sendObserverEvent(subId, data) {
  state.worker?.postMessage({ type: "api_event", payload: { sub_id: subId, data } });
}

function handleApiCall(payload, binary = null) {
  const { req_id: reqId, ns, method, args } = payload;
  if (state.pendingOps.length > 0) {
    flushPendingOps();
  }
  const reply = (value = null, error = null, xferBinary = null) => {
    if (!reqId) return;
    if (xferBinary instanceof ArrayBuffer) {
      state.worker?.postMessage(
        { type: "api_result", payload: { req_id: reqId, error }, binary: xferBinary },
        [xferBinary],
      );
      return;
    }
    state.worker?.postMessage({ type: "api_result", payload: { req_id: reqId, value, error } });
  };

  let value = null;
  let error = null;
  try {
    if (ns === "storage" || ns === "session_storage") {
      const store = ns === "session_storage" ? sessionStorage : localStorage;
      if (method === "get") value = store.getItem(String(args[0]));
      else if (method === "set") store.setItem(String(args[0]), String(args[1] ?? ""));
      else if (method === "remove") store.removeItem(String(args[0]));
      else if (method === "clear") store.clear();
    } else if (ns === "document") {
      if (method === "set_title") document.title = String(args[0] || "PyFront");
      else if (method === "set_theme") {
        const mode = args[0] === "dark" ? "dark" : "light";
        document.documentElement.dataset.pfTheme = mode;
        try { localStorage.setItem(THEME_STORAGE_KEY, mode); } catch {}
      }
    } else if (ns === "dom" && method === "focus") {
      const target = resolveTargetElement(args[0]);
      target?.focus?.();
    } else if (ns === "location") {
      if (method === "navigate" && args[0]) {
        window.history.pushState({}, "", String(args[0]));
      } else if (method === "replace" && args[0]) {
        window.history.replaceState({}, "", String(args[0]));
      } else if (method === "back") {
        window.history.back();
      } else if (method === "forward") {
        window.history.forward();
      }
    } else if (ns === "window") {
      if (method === "size") {
        value = { width: window.innerWidth, height: window.innerHeight };
      } else if (method === "scroll_to") {
        window.scrollTo({
          left: Number(args[0] || 0),
          top: Number(args[1] || 0),
          behavior: args[2] === "smooth" ? "smooth" : "auto",
        });
      }
    } else if (ns === "clipboard") {
      if (!navigator.clipboard) {
        error = "PermissionDenied: Clipboard API is unavailable in this browser context.";
      } else if (method === "copy_text") {
        navigator.clipboard.writeText(String(args[0] || "")).then(
          () => reply(true, null),
          (e) => reply(null, `PermissionDenied: ${String(e)}`),
        );
        return;
      } else if (method === "read_text") {
        navigator.clipboard.readText().then(
          (txt) => reply(txt, null),
          (e) => reply(null, `PermissionDenied: ${String(e)}`),
        );
        return;
      }
    } else if (ns === "files") {
      if (method === "pick") {
        const multiple = Boolean(args[0]);
        const accept = String(args[1] || "");
        const picker = document.createElement("input");
        picker.type = "file";
        picker.style.display = "none";
        picker.multiple = multiple;
        if (accept) picker.accept = accept;
        document.body.appendChild(picker);
        let settled = false;
        const cleanupPicker = () => picker.remove();
        picker.addEventListener("change", () => {
          if (settled) return;
          settled = true;
          const metas = Array.from(picker.files || []).map(registerFile);
          cleanupPicker();
          reply(metas, null);
        });
        picker.addEventListener("cancel", () => {
          if (settled) return;
          settled = true;
          cleanupPicker();
          reply([], null);
        });
        picker.click();
        return;
      }
      if (method === "read_bytes") {
        const [fileId, maxBytes] = args;
        const file = state.fileStore.get(fileId);
        if (!file) {
          reply(null, "File reference not found or expired.");
          return;
        }
        if (maxBytes && file.size > Number(maxBytes)) {
          reply(null, `File ${file.name} exceeds max bytes (${maxBytes}).`);
          return;
        }
        file.arrayBuffer().then(
          (ab) => reply(null, null, ab),
          (e) => reply(null, String(e)),
        );
        return;
      }
      if (method === "preview_url") {
        const file = state.fileStore.get(args[0]);
        if (!file) {
          error = "File reference not found for preview.";
        } else {
          const url = URL.createObjectURL(file);
          state.objectUrls.add(url);
          value = url;
        }
      } else if (method === "revoke_preview") {
        const url = String(args[0] || "");
        if (url) {
          URL.revokeObjectURL(url);
          state.objectUrls.delete(url);
        }
      } else if (method === "download_bytes") {
        const filename = String(args[0] || "download.bin");
        const mimeType = String(args[1] || "application/octet-stream");
        const blob = new Blob([binary || new ArrayBuffer(0)], { type: mimeType });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = filename;
        a.style.display = "none";
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
      } else if (method === "upload") {
        const [fileId, uploadUrl, fileName, mimeType, subId, maxBytes] = args;
        const file = state.fileStore.get(fileId);
        if (!file) {
          reply(null, "File reference not found for upload.");
          return;
        }
        if (maxBytes && file.size > Number(maxBytes)) {
          reply(null, `Upload exceeds max bytes (${maxBytes}).`);
          return;
        }
        const xhr = new XMLHttpRequest();
        xhr.open("POST", String(uploadUrl || "/_pyfront/upload"), true);
        if (state.bootstrapData?.session_id) {
          xhr.setRequestHeader("X-PyFront-Session-Id", state.bootstrapData.session_id);
        }
        if (state.bootstrapData?.session_token) {
          xhr.setRequestHeader("X-PyFront-Session-Token", state.bootstrapData.session_token);
        }
        xhr.setRequestHeader("X-PyFront-Filename", encodeURIComponent(String(fileName || file.name)));
        xhr.setRequestHeader("X-PyFront-Content-Type", String(mimeType || file.type || "application/octet-stream"));
        xhr.setRequestHeader("Content-Type", "application/octet-stream");
        xhr.upload.onprogress = (pe) => {
          const total = pe.lengthComputable && pe.total > 0 ? pe.total : file.size || 1;
          const pct = Math.min(100, (pe.loaded / total) * 100);
          sendObserverEvent(subId, { loaded: pe.loaded, total, percent: pct });
        };
        xhr.onload = () => {
          sendObserverEvent(subId, { loaded: file.size, total: file.size, percent: 100 });
          let parsed = null;
          try { parsed = JSON.parse(xhr.responseText || "{}"); } catch {}
          if (xhr.status >= 200 && xhr.status < 300) {
            reply(parsed || { ok: true, status: xhr.status }, null);
          } else {
            reply(null, parsed?.error || `Upload failed (HTTP ${xhr.status})`);
          }
        };
        xhr.onerror = () => reply(null, "Network error during upload.");
        xhr.send(file);
        return;
      }
    } else if (ns === "canvas") {
      if (method === "to_data_url") {
        loadCanvasModule().then((mod) => {
          const ctrl = mod.getCanvasController(String(args[0] || ""));
          if (!ctrl) reply(null, "Canvas controller not mounted.");
          else reply(ctrl.toDataUrl(String(args[1] || "image/png"), Number(args[2] ?? 0.92)), null);
        });
        return;
      }
      if (method === "download_png") {
        loadCanvasModule().then((mod) => {
          const ctrl = mod.getCanvasController(String(args[0] || ""));
          if (!ctrl) {
            reply(null, "Canvas controller not mounted.");
            return;
          }
          const dataUrl = ctrl.toDataUrl("image/png", 0.95);
          const a = document.createElement("a");
          a.href = dataUrl;
          a.download = String(args[1] || "canvas.png");
          a.style.display = "none";
          document.body.appendChild(a);
          a.click();
          a.remove();
          reply(true, null);
        });
        return;
      }
    } else if (ns === "svg") {
      if (method === "download_png") {
        void loadSvgModule().then(async (mod) => {
          const ctrl = mod.getSvgController(String(args[0] || ""));
          if (!ctrl) {
            reply(null, "SVG controller not mounted.");
            return;
          }
          try {
            const dataUrl = await ctrl.exportPngDataUrl();
            const a = document.createElement("a");
            a.href = dataUrl;
            a.download = String(args[1] || "graphic.png");
            a.style.display = "none";
            document.body.appendChild(a);
            a.click();
            a.remove();
            reply(true, null);
          } catch (err) {
            reply(null, String(err));
          }
        });
        return;
      }
    } else if (ns === "gfx_anim") {
      const backend = String(args[0] || "");
      const rootId = String(args[1] || "");
      const onAnimDone = (animId, animState, values) => {
        sendObserverEvent(animId, { state: animState, values });
      };
      if (method === "play") {
        const spec = args[2];
        const loader = backend === "svg" ? loadSvgModule() : loadCanvasModule();
        void loader.then((mod) => {
          const ctrl =
            backend === "svg" ? mod.getSvgController(rootId) : mod.getCanvasController(rootId);
          ctrl?.startAnimation(spec, onAnimDone);
        });
      } else if (method === "control") {
        const animId = String(args[2] || "");
        const action = String(args[3] || "");
        const mod = backend === "svg" ? svgMod : canvasMod;
        const ctrl =
          backend === "svg" ? mod?.getSvgController(rootId) : mod?.getCanvasController(rootId);
        ctrl?.controlAnimation(animId, action);
      }
    } else if (ns === "observer") {
      const subId = String(args[0] || "");
      if (method === "unobserve") {
        const existing = state.observers.get(subId);
        if (existing) {
          try { existing.disconnect(); } catch {}
          state.observers.delete(subId);
        }
      } else if (method === "observe_resize") {
        const targetId = String(args[1] || "");
        const target = resolveTargetElement(targetId);
        if (target && typeof ResizeObserver !== "undefined") {
          const ro = new ResizeObserver((entries) => {
            const entry = entries[0];
            if (!entry) return;
            const rect = entry.contentRect;
            sendObserverEvent(subId, { width: Math.round(rect.width * 100) / 100, height: Math.round(rect.height * 100) / 100 });
          });
          ro.observe(target);
          state.observers.set(subId, { nodeId: targetId, disconnect: () => ro.disconnect() });
        }
      } else if (method === "observe_intersection") {
        const targetId = String(args[1] || "");
        const threshold = Number(args[2] ?? 0);
        const target = resolveTargetElement(targetId);
        if (target && typeof IntersectionObserver !== "undefined") {
          const io = new IntersectionObserver(
            (entries) => {
              const entry = entries[0];
              if (!entry) return;
              sendObserverEvent(subId, {
                is_intersecting: Boolean(entry.isIntersecting),
                intersection_ratio: Number(entry.intersectionRatio || 0),
              });
            },
            { threshold },
          );
          io.observe(target);
          state.observers.set(subId, { nodeId: targetId, disconnect: () => io.disconnect() });
        }
      } else if (method === "observe_window_resize") {
        const handler = () => sendObserverEvent(subId, { width: window.innerWidth, height: window.innerHeight });
        window.addEventListener("resize", handler);
        state.observers.set(subId, { disconnect: () => window.removeEventListener("resize", handler) });
      } else if (method === "observe_scroll") {
        const handler = () => sendObserverEvent(subId, { x: window.scrollX, y: window.scrollY });
        window.addEventListener("scroll", handler, { passive: true });
        state.observers.set(subId, { disconnect: () => window.removeEventListener("scroll", handler) });
      } else if (method === "on_visibility_change") {
        const handler = () =>
          sendObserverEvent(subId, { state: document.visibilityState, hidden: Boolean(document.hidden) });
        document.addEventListener("visibilitychange", handler);
        state.observers.set(subId, {
          disconnect: () => document.removeEventListener("visibilitychange", handler),
        });
      }
    } else if (ns === "view3d") {
      if (method === "upload_geometry") {
        const viewId = String(args[0] || "");
        const geomId = String(args[1] || "");
        const header = args[2] || {};
        const ctrl = graphics3dMod?.getView3DController(viewId);
        if (ctrl && binary) {
          ctrl.uploadBinaryGeometry(geomId, header, binary);
        } else if (binary) {
          const hostEl = state.nodeMap.get(viewId);
          if (hostEl) {
            hostEl._pf3DPendingBuffers = hostEl._pf3DPendingBuffers || [];
            hostEl._pf3DPendingBuffers.push({ geomId, header, binary });
          } else {
            let entry = earlyView3DBinary.get(viewId);
            if (!entry) {
              entry = { buffers: [], textures: [], instances: [], gltfs: [] };
              earlyView3DBinary.set(viewId, entry);
            }
            entry.buffers.push({ geomId, header, binary });
          }
        }
        reply(true, null);
        return;
      }
      if (method === "upload_texture") {
        const viewId = String(args[0] || "");
        const texId = String(args[1] || "");
        const texSpec = args[2] || {};
        const ctrl = graphics3dMod?.getView3DController(viewId);
        if (ctrl && binary) {
          ctrl.uploadBinaryTexture(texId, texSpec, binary);
        } else if (binary) {
          const hostEl = state.nodeMap.get(viewId);
          if (hostEl) {
            hostEl._pf3DPendingTextures = hostEl._pf3DPendingTextures || [];
            hostEl._pf3DPendingTextures.push({ texId, spec: texSpec, binary });
          } else {
            let entry = earlyView3DBinary.get(viewId);
            if (!entry) {
              entry = { buffers: [], textures: [], instances: [], gltfs: [] };
              earlyView3DBinary.set(viewId, entry);
            }
            entry.textures.push({ texId, spec: texSpec, binary });
          }
        }
        reply(true, null);
        return;
      }
      if (method === "upload_instances") {
        const viewId = String(args[0] || "");
        const objId = String(args[1] || "");
        const header = args[2] || {};
        const ctrl = graphics3dMod?.getView3DController(viewId);
        if (ctrl && binary) {
          ctrl.uploadBinaryInstances(objId, header, binary);
        } else if (binary) {
          const hostEl = state.nodeMap.get(viewId);
          if (hostEl) {
            hostEl._pf3DPendingInstances = hostEl._pf3DPendingInstances || [];
            hostEl._pf3DPendingInstances.push({ objId, header, binary });
          } else {
            let entry = earlyView3DBinary.get(viewId);
            if (!entry) {
              entry = { buffers: [], textures: [], instances: [], gltfs: [] };
              earlyView3DBinary.set(viewId, entry);
            }
            entry.instances.push({ objId, header, binary });
          }
        }
        reply(true, null);
        return;
      }
      if (method === "upload_gltf") {
        const viewId = String(args[0] || "");
        const objId = String(args[1] || "");
        const ctrl = graphics3dMod?.getView3DController(viewId);
        if (ctrl && binary) {
          ctrl.uploadBinaryGltf(objId, binary);
        } else if (binary) {
          const hostEl = state.nodeMap.get(viewId);
          if (hostEl) {
            hostEl._pf3DPendingGltf = hostEl._pf3DPendingGltf || [];
            hostEl._pf3DPendingGltf.push({ objId, binary });
          } else {
            let entry = earlyView3DBinary.get(viewId);
            if (!entry) {
              entry = { buffers: [], textures: [], instances: [], gltfs: [] };
              earlyView3DBinary.set(viewId, entry);
            }
            entry.gltfs.push({ objId, binary });
          }
        }
        reply(true, null);
        return;
      }
    }
  } catch (e) {
    error = String(e);
  }
  reply(value, error);
}

function setupDelegatedEvents() {
  const root = document.getElementById("pf-root");
  if (!root || root._pfDelegated) return;
  root._pfDelegated = true;

  const forward = (evName, target, extra = {}) => {
    const nodeEl = target?.closest?.("[data-pf-id]");
    if (!nodeEl) return;
    const nodeId = nodeEl.getAttribute("data-pf-id");
    const bindings = state.eventMap.get(nodeId);
    const handlerId = bindings?.[evName];
    if (!handlerId || !state.worker) return;
    const val = target.type === "checkbox" ? Boolean(target.checked) : (target.value ?? null);
    state.worker.postMessage({
      type: "dom_event",
      payload: {
        handler_id: handlerId,
        name: evName,
        target_id: nodeId,
        value: val,
        ...extra,
      },
    });
  };

  root.addEventListener("click", (ev) => {
    const linkEl = ev.target?.closest?.("a.pf-link[data-pf-id]");
    if (linkEl && !ev.metaKey && !ev.ctrlKey && !ev.shiftKey && ev.button === 0) {
      ev.preventDefault();
      forward("click", linkEl);
      return;
    }
    forward("click", ev.target);
  });
  root.addEventListener("input", (ev) => forward("input", ev.target));
  root.addEventListener("change", (ev) => forward("change", ev.target));
  root.addEventListener("submit", (ev) => {
    ev.preventDefault();
    forward("submit", ev.target);
  });
  root.addEventListener("dragover", (ev) => {
    const nodeEl = ev.target?.closest?.("[data-pf-id]");
    if (!nodeEl) return;
    const bindings = state.eventMap.get(nodeEl.getAttribute("data-pf-id"));
    if (bindings?.drop) ev.preventDefault();
  });
  root.addEventListener("drop", (ev) => {
    const nodeEl = ev.target?.closest?.("[data-pf-id]");
    if (!nodeEl) return;
    const bindings = state.eventMap.get(nodeEl.getAttribute("data-pf-id"));
    if (!bindings?.drop) return;
    ev.preventDefault();
    const files = Array.from(ev.dataTransfer?.files || []).map(registerFile);
    forward("drop", nodeEl, { files });
  });

  if (!window._pfGlobalEvents) {
    window._pfGlobalEvents = true;
    window.addEventListener("popstate", () => {
      state.worker?.postMessage({
        type: "popstate",
        path: `${window.location.pathname}${window.location.search}`,
      });
    });
    window.addEventListener("keydown", (ev) => {
      if (ev.key === "Escape") {
        const modals = document.querySelectorAll("#pf-root [data-pf-modal]");
        const topModal = modals[modals.length - 1];
        if (topModal) {
          forward("close", topModal, { key: "Escape" });
        }
      }
    });
  }
}

function collectInitialStorage() {
  const out = {};
  try {
    for (let i = 0; i < localStorage.length; i++) {
      const k = localStorage.key(i);
      if (k && k.startsWith("pf_")) {
        out[k] = localStorage.getItem(k);
      }
    }
  } catch {}
  return out;
}

async function startRuntime(isRecovery = false, generation = runtimeGeneration) {
  const tStart = performance.now();
  const cfg = readShellConfig();
  void registerRuntimeServiceWorker(cfg);
  state.mounted = false;
  if (!isRecovery) {
    state.crashRecoveries = 0;
    state.lastError = null;
  }
  cleanupAllResources();
  if (state.worker) {
    state.worker.terminate();
    state.worker = null;
  }

  setLifecycle(
    isRecovery ? "recovering" : "downloading",
    isRecovery ? `Recovering Python Worker (attempt ${state.crashRecoveries})` : "Fetching session bootstrap",
  );
  if (!isRecovery) {
    renderLoadingShell(cfg, "Fetching session bootstrap");
  }

  try {
    // Spawn Web Worker and start prefetching Pyodide + client bundle immediately in parallel with /_pyfront/bootstrap
    const worker = new Worker("/_pyfront/bridge/worker.js", { type: "module" });
    workerStartCount += 1;
    state.worker = worker;
    if (cfg.pyodideUrl && cfg.clientBundleUrl) {
      worker.postMessage({
        type: "prefetch",
        pyodideBaseUrl: `${window.location.origin}${cfg.pyodideUrl}`,
        clientBundleUrl: `${window.location.origin}${cfg.clientBundleUrl}`,
      });
    }

    const path = `${window.location.pathname}${window.location.search}`;
    const resp = await fetch(`${cfg.bootstrapUrl}?path=${encodeURIComponent(path)}`, {
      headers: { Accept: "application/json" },
    });
    if (generation !== runtimeGeneration) {
      worker.terminate();
      if (state.worker === worker) state.worker = null;
      return;
    }
    if (!resp.ok) {
      throw new Error(`Bootstrap failed (HTTP ${resp.status})`);
    }
    const boot = await resp.json();
    state.bootstrapData = boot;
    if (boot.title) document.title = boot.title;

    let themeMode = boot.theme === "dark" ? "dark" : "light";
    try {
      const saved = localStorage.getItem(THEME_STORAGE_KEY);
      if (saved === "light" || saved === "dark") themeMode = saved;
    } catch {}
    document.documentElement.dataset.pfTheme = themeMode;
    for (const [k, v] of Object.entries(boot.theme_tokens || {})) {
      if (k.startsWith("--")) document.documentElement.style.setProperty(k, v);
    }

    setupDelegatedEvents();

    const wsProto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const rpcWsUrl = `${wsProto}//${window.location.host}${boot.rpc_url}?session_id=${encodeURIComponent(
      boot.session_id,
    )}&token=${encodeURIComponent(boot.session_token)}`;

    worker.addEventListener("message", (ev) => {
      if (generation !== runtimeGeneration || state.worker !== worker) return;
      state.workerMsgCount += 1;
      const msg = ev.data;
      if (!msg) return;
      if (msg.type === "lifecycle") {
        setLifecycle(msg.state, msg.detail);
        if (msg.state === "failed") renderFailureShell(msg.detail || "Worker failed.");
      } else if (msg.type === "patches") {
        if (msg.info) state.info = msg.info;
        enqueueOps(msg.ops);
      } else if (msg.type === "api_call") {
        handleApiCall(msg.payload, msg.binary || null);
      } else if (msg.type === "ready") {
        state.wasReadyOnce = true;
        state.info = msg.info;
        state.timings = {
          ...msg.timings,
          totalMainToReadyMs: performance.now() - tStart,
        };
        flushPendingOps();
        setLifecycle("ready");
      } else if (msg.type === "telemetry") {
        const res = state.pendingTelemetry.get(msg.reqId);
        if (res) {
          state.pendingTelemetry.delete(msg.reqId);
          res(msg);
        }
      }
    });

    worker.addEventListener("error", (ev) => {
      if (generation !== runtimeGeneration || state.worker !== worker) return;
      const reason = `Web Worker crashed: ${ev.message || "unknown error"}`;
      state.lastError = { op: "worker_error", message: reason };
      if (state.wasReadyOnce && state.crashRecoveries < state.maxRecoveries) {
        state.crashRecoveries += 1;
        setLifecycle("recovering", reason);
        void startRuntime(true, generation);
        return;
      }
      setLifecycle("failed", reason);
      renderFailureShell(reason);
    });

    worker.postMessage({
      type: "init",
      config: {
        pyodideBaseUrl: `${window.location.origin}${boot.pyodide_url}`,
        pyodideVersion: boot.pyodide_version,
        clientBundleUrl: `${window.location.origin}${boot.client_bundle_url}`,
        path: boot.path,
        theme: themeMode,
        debug: Boolean(boot.debug),
        rpcWsUrl,
        initialStorage: collectInitialStorage(),
      },
    });
  } catch (err) {
    if (generation !== runtimeGeneration) return;
    const message = err instanceof Error ? err.message : String(err);
    setLifecycle("failed", message);
    renderFailureShell(message);
    throw err instanceof Error ? err : new Error(message);
  }
}

async function ensureRuntime(retry = false) {
  if (state.lifecycle === "ready" && state.worker) {
    return Promise.resolve();
  }
  if (runtimeStartPromise) return runtimeStartPromise;
  if (retry && state.lifecycle !== "failed" && state.lifecycle !== "not_started") {
    return Promise.resolve();
  }
  const generation = ++runtimeGeneration;
  runtimeStartPromise = new Promise((resolve, reject) => {
    const settle = (event) => {
      if (event.state === "ready") {
        runtimeSubscribers.delete(settle);
        runtimeReject = null;
        resolve();
      } else if (event.state === "failed") {
        runtimeSubscribers.delete(settle);
        runtimeReject = null;
        runtimeStartPromise = null;
        reject(new Error(event.detail || "PyFront runtime initialization failed"));
      }
    };
    runtimeSubscribers.add(settle);
    runtimeReject = reject;
    void startRuntime(false, generation).catch((err) => {
      runtimeSubscribers.delete(settle);
      runtimeReject = null;
      runtimeStartPromise = null;
      reject(err);
    });
  });
  return runtimeStartPromise;
}

window.__PYFRONT_RUNTIME__ = {
  get lifecycle() { return state.lifecycle; },
  get status() { return normalizeLifecycle(state.lifecycle); },
  get workerStartCount() { return workerStartCount; },
  get isStarting() { return Boolean(runtimeStartPromise) && state.lifecycle !== "ready"; },
  get patchCount() { return state.patchCount; },
  get workerMsgCount() { return state.workerMsgCount; },
  get crashRecoveries() { return state.crashRecoveries; },
  get timings() { return state.timings; },
  get info() { return state.info; },
  diagnostics: () => ({
    lifecycle: state.lifecycle,
    crashRecoveries: state.crashRecoveries,
    snapshotHit: Boolean(state.timings?.snapshotHit),
    timings: state.timings,
    patchCount: state.patchCount,
    workerMsgCount: state.workerMsgCount,
    activeObservers: state.observers.size,
    trackedObjectUrls: state.objectUrls.size,
    lastError: state.lastError,
  }),
  isMounted: () => Boolean(state.mounted),
  hasWorker: () => Boolean(state.worker),
  ensureStarted: () => ensureRuntime(false),
  ensureReady: () => ensureRuntime(false),
  subscribe: (subscriber, options = {}) => {
    if (typeof subscriber !== "function") {
      throw new TypeError("PyFront runtime subscriber must be a function");
    }
    runtimeSubscribers.add(subscriber);
    if (options.immediate !== false) {
      subscriber({
        state: normalizeLifecycle(state.lifecycle),
        rawState: state.lifecycle,
        detail: state.lastError?.message || "",
      });
    }
    return () => runtimeSubscribers.delete(subscriber);
  },
  retry: () => ensureRuntime(true),
  dispose: () => {
    runtimeGeneration += 1;
    if (runtimeReject) {
      runtimeReject(new Error("PyFront runtime was disposed during initialization"));
      runtimeReject = null;
    }
    if (state.worker) {
      state.worker.terminate();
      state.worker = null;
    }
    cleanupAllResources();
    runtimeStartPromise = null;
    runtimeSubscribers.clear();
    state.mounted = false;
    setLifecycle("not_started", "Runtime disposed");
  },
  simulateCrash: () => {
    state.worker?.terminate();
    state.worker = null;
    setLifecycle("failed", "Simulated Worker crash for recovery testing.");
    renderFailureShell("Simulated Worker crash for recovery testing.");
  },
  simulateWorkerError: (message = "Simulated Worker error") => {
    state.worker?.dispatchEvent(new ErrorEvent("error", { message }));
  },
  getTelemetry: () =>
    new Promise((resolve) => {
      if (!state.worker) {
        resolve({ wasmBytes: 0, info: state.info });
        return;
      }
      state.telemetrySeq += 1;
      const reqId = `t_${state.telemetrySeq}`;
      state.pendingTelemetry.set(reqId, resolve);
      state.worker.postMessage({ type: "get_telemetry", reqId });
    }),
};

const initialConfig = readShellConfig();
if (initialConfig.backgroundStart) {
  void ensureRuntime(false).catch((err) => {
    console.error("[PyFront] Background runtime initialization failed:", err);
  });
} else {
  setLifecycle("not_started", "Background runtime start disabled");
}
