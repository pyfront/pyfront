// Lazy-loaded internal PyFront Native SVG DOM Renderer & Event Delegator.
// Uses strict http://www.w3.org/2000/svg namespace nodes and surgical attribute/child patching.

import { createTweenRunner } from "./anim.js";

const SVG_NS = "http://www.w3.org/2000/svg";
const XLINK_NS = "http://www.w3.org/1999/xlink";

const ALLOWED_SVG_TAGS = new Set([
  "svg",
  "g",
  "defs",
  "title",
  "desc",
  "rect",
  "circle",
  "ellipse",
  "line",
  "polyline",
  "polygon",
  "path",
  "text",
  "tspan",
  "linearGradient",
  "radialGradient",
  "stop",
  "pattern",
  "clipPath",
  "mask",
  "filter",
  "feGaussianBlur",
  "feDropShadow",
  "feColorMatrix",
  "feComponentTransfer",
  "feFuncA",
  "feOffset",
  "feBlend",
  "image",
]);

const UNSAFE_URL_RE = /^\s*(javascript:|vbscript:|data:\s*text\/html)/i;
const UNSAFE_CSS_RE = /(javascript:|expression\s*\(|behavior\s*:|@import|<\/style)/i;

const svgControllers = new Map(); // rootVdomId -> controller

function setSvgAttribute(el, name, value) {
  if (!name || typeof name !== "string") return;
  const lower = name.toLowerCase();
  if (lower.startsWith("on")) return; // defense-in-depth: block inline JS event attrs

  if (value === null || value === undefined || value === false) {
    el.removeAttribute(name);
    return;
  }
  const str = value === true ? "" : String(value);
  if ((lower === "href" || lower === "xlink:href") && UNSAFE_URL_RE.test(str)) {
    return;
  }
  if (lower === "style" && UNSAFE_CSS_RE.test(str)) {
    return;
  }
  if (name === "xlink:href") {
    el.setAttributeNS(XLINK_NS, "href", str);
    return;
  }
  el.setAttribute(name, str);
}

function buildSvgElement(node, nodeMap) {
  const tag = String(node.tag || "g");
  if (!ALLOWED_SVG_TAGS.has(tag)) {
    throw new Error(`Unsupported or unsafe SVG element tag: ${tag}`);
  }
  const el = document.createElementNS(SVG_NS, tag);
  if (node.id) {
    el.setAttribute("data-pf-svg-id", String(node.id));
    nodeMap.set(String(node.id), el);
  }
  const attrs = node.attrs || {};
  for (const [k, v] of Object.entries(attrs)) {
    setSvgAttribute(el, k, v);
  }
  if (node.style && typeof node.style === "object") {
    for (const [prop, val] of Object.entries(node.style)) {
      const s = String(val);
      if (!UNSAFE_CSS_RE.test(s)) el.style.setProperty(prop, s);
    }
  }
  if (node.text != null) {
    el.appendChild(document.createTextNode(String(node.text)));
  }
  const children = node.children || [];
  if (children.length > 1) {
    const frag = document.createDocumentFragment();
    for (const ch of children) {
      frag.appendChild(buildSvgElement(ch, nodeMap));
    }
    el.appendChild(frag);
  } else if (children.length === 1) {
    el.appendChild(buildSvgElement(children[0], nodeMap));
  }
  return el;
}

function purgeSvgMap(el, nodeMap) {
  if (!el || el.nodeType !== Node.ELEMENT_NODE) return;
  const sid = el.getAttribute?.("data-pf-svg-id");
  if (sid) nodeMap.delete(sid);
  for (const ch of el.childNodes || []) {
    purgeSvgMap(ch, nodeMap);
  }
}

export function attachSvg(mountEl, rootVdomId, treePayload, forwardSvgEvent) {
  let controller = svgControllers.get(rootVdomId);
  if (controller) return controller;

  const nodeMap = new Map();
  let lastMoveSent = 0;
  let throttleMs = Number(treePayload?.throttle_ms ?? 16);

  const svgRoot = buildSvgElement(treePayload.root, nodeMap);
  svgRoot.classList.add("pf-svg");
  if (!svgRoot.hasAttribute("tabindex")) svgRoot.setAttribute("tabindex", "0");
  svgRoot.style.touchAction = "none";
  mountEl.innerHTML = "";
  mountEl.appendChild(svgRoot);

  let pendingMoveEv = null;
  let moveRafId = 0;
  let disposed = false;

  const toSvgCoords = (clientX, clientY) => {
    try {
      const ctm = svgRoot.getScreenCTM?.();
      if (ctm && typeof DOMPoint !== "undefined") {
        const pt = new DOMPoint(clientX, clientY).matrixTransform(ctm.inverse());
        return { x: pt.x, y: pt.y };
      }
    } catch {}
    const rect = svgRoot.getBoundingClientRect();
    return { x: clientX - rect.left, y: clientY - rect.top };
  };

  const collectChain = (target) => {
    const chain = [];
    let cur = target?.closest?.("[data-pf-svg-id]") || null;
    while (cur && svgRoot.contains(cur)) {
      const sid = cur.getAttribute("data-pf-svg-id");
      if (sid) chain.push(sid);
      if (cur === svgRoot) break;
      cur = cur.parentElement?.closest?.("[data-pf-svg-id]") || null;
    }
    return chain;
  };

  const emitPointer = (name, ev) => {
    const chain = collectChain(ev.target);
    if (chain.length === 0) return;
    const svgPt = toSvgCoords(ev.clientX, ev.clientY);
    const handleEl = ev.target?.closest?.("[data-pf-handle]");
    forwardSvgEvent(rootVdomId, {
      name,
      target_id: chain[0],
      chain,
      handle: handleEl?.getAttribute?.("data-pf-handle") || null,
      client_x: ev.clientX,
      client_y: ev.clientY,
      svg_x: svgPt.x,
      svg_y: svgPt.y,
      button: ev.button ?? 0,
      buttons: ev.buttons ?? 0,
      pointer_id: ev.pointerId ?? 1,
      pointer_type: ev.pointerType || "mouse",
      shift_key: Boolean(ev.shiftKey),
      ctrl_key: Boolean(ev.ctrlKey),
      alt_key: Boolean(ev.altKey),
      meta_key: Boolean(ev.metaKey),
      timestamp: Number(ev.timeStamp ?? performance.now()),
    });
  };

  const flushPendingMove = () => {
    if (moveRafId) {
      cancelAnimationFrame(moveRafId);
      moveRafId = 0;
    }
    if (pendingMoveEv) {
      const ev = pendingMoveEv;
      pendingMoveEv = null;
      lastMoveSent = performance.now();
      emitPointer("pointermove", ev);
    }
  };

  const scheduleMoveFlush = () => {
    if (disposed || moveRafId || !pendingMoveEv) return;
    moveRafId = requestAnimationFrame(() => {
      moveRafId = 0;
      if (disposed || !pendingMoveEv) return;
      const now = performance.now();
      if (throttleMs > 0 && now - lastMoveSent < throttleMs) {
        scheduleMoveFlush();
        return;
      }
      const nextEv = pendingMoveEv;
      pendingMoveEv = null;
      lastMoveSent = now;
      emitPointer("pointermove", nextEv);
    });
  };

  let pointerDownActive = false;
  let pointerCaptured = false;
  let pointerDownX = 0;
  let pointerDownY = 0;

  const onClick = (ev) => emitPointer("click", ev);
  const onDblClick = (ev) => emitPointer("dblclick", ev);
  const onPointerDown = (ev) => {
    pointerDownActive = true;
    pointerCaptured = false;
    pointerDownX = ev.clientX ?? 0;
    pointerDownY = ev.clientY ?? 0;
    svgRoot.focus?.({ preventScroll: true });
    emitPointer("pointerdown", ev);
  };
  const onPointerUp = (ev) => {
    pointerDownActive = false;
    flushPendingMove();
    if (pointerCaptured) {
      pointerCaptured = false;
      try { svgRoot.releasePointerCapture?.(ev.pointerId); } catch {}
    }
    emitPointer("pointerup", ev);
  };
  const onPointerCancel = (ev) => {
    pointerDownActive = false;
    flushPendingMove();
    if (pointerCaptured) {
      pointerCaptured = false;
      try { svgRoot.releasePointerCapture?.(ev.pointerId); } catch {}
    }
    emitPointer("pointercancel", ev);
  };
  const onPointerMove = (ev) => {
    if (pointerDownActive && !pointerCaptured && (ev.buttons || 0) !== 0) {
      const dx = (ev.clientX ?? 0) - pointerDownX;
      const dy = (ev.clientY ?? 0) - pointerDownY;
      if (dx * dx + dy * dy >= 4) {
        pointerCaptured = true;
        try { svgRoot.setPointerCapture?.(ev.pointerId); } catch {}
      }
    }
    pendingMoveEv = ev;
    scheduleMoveFlush();
  };
  const onPointerOver = (ev) => {
    const related = ev.relatedTarget?.closest?.("[data-pf-svg-id]");
    const target = ev.target?.closest?.("[data-pf-svg-id]");
    if (target && target !== related) emitPointer("pointerenter", ev);
  };
  const onPointerOut = (ev) => {
    const related = ev.relatedTarget?.closest?.("[data-pf-svg-id]");
    const target = ev.target?.closest?.("[data-pf-svg-id]");
    if (target && target !== related) emitPointer("pointerleave", ev);
  };
  const onWheel = (ev) => {
    const chain = collectChain(ev.target);
    if (chain.length === 0) return;
    const svgPt = toSvgCoords(ev.clientX, ev.clientY);
    forwardSvgEvent(rootVdomId, {
      name: "wheel",
      target_id: chain[0],
      chain,
      client_x: ev.clientX,
      client_y: ev.clientY,
      svg_x: svgPt.x,
      svg_y: svgPt.y,
      delta_x: ev.deltaX,
      delta_y: ev.deltaY,
      shift_key: Boolean(ev.shiftKey),
      ctrl_key: Boolean(ev.ctrlKey),
    });
  };
  const onKeyDown = (ev) => {
    const chain = collectChain(ev.target);
    forwardSvgEvent(rootVdomId, {
      name: "keydown",
      target_id: chain[0] || svgRoot.getAttribute("data-pf-svg-id") || "",
      chain,
      key: ev.key,
      code: ev.code,
      shift_key: Boolean(ev.shiftKey),
      ctrl_key: Boolean(ev.ctrlKey),
      alt_key: Boolean(ev.altKey),
      meta_key: Boolean(ev.metaKey),
    });
  };
  const onFocusIn = (ev) => emitPointer("focus", { ...ev, clientX: 0, clientY: 0, button: 0, buttons: 0 });
  const onFocusOut = (ev) => emitPointer("blur", { ...ev, clientX: 0, clientY: 0, button: 0, buttons: 0 });

  svgRoot.addEventListener("click", onClick);
  svgRoot.addEventListener("dblclick", onDblClick);
  svgRoot.addEventListener("pointerdown", onPointerDown);
  svgRoot.addEventListener("pointerup", onPointerUp);
  svgRoot.addEventListener("pointercancel", onPointerCancel);
  svgRoot.addEventListener("pointermove", onPointerMove);
  svgRoot.addEventListener("pointerover", onPointerOver);
  svgRoot.addEventListener("pointerout", onPointerOut);
  svgRoot.addEventListener("wheel", onWheel, { passive: true });
  svgRoot.addEventListener("keydown", onKeyDown);
  svgRoot.addEventListener("focusin", onFocusIn);
  svgRoot.addEventListener("focusout", onFocusOut);

  const applyPatch = (op) => {
    switch (op.op) {
      case "svg_set_attr": {
        const el = nodeMap.get(String(op.target_id));
        if (el) setSvgAttribute(el, op.attr, op.value);
        if (op.attr === "throttle_ms") throttleMs = Number(op.value ?? 16);
        return;
      }
      case "svg_set_style": {
        const el = nodeMap.get(String(op.target_id));
        if (el && op.style && typeof op.style === "object") {
          for (const [k, v] of Object.entries(op.style)) {
            const s = String(v);
            if (!UNSAFE_CSS_RE.test(s)) el.style.setProperty(k, s);
          }
        }
        return;
      }
      case "svg_set_text": {
        const el = nodeMap.get(String(op.target_id));
        if (el) {
          const str = String(op.value ?? "");
          if (el.children.length === 0) {
            el.textContent = str;
          } else {
            const first = el.firstChild;
            if (first && first.nodeType === Node.TEXT_NODE) {
              first.nodeValue = str;
            } else {
              el.prepend(document.createTextNode(str));
            }
          }
        }
        return;
      }
      case "svg_insert": {
        const parent = nodeMap.get(String(op.parent_id));
        if (!parent) return;
        const childEl = buildSvgElement(op.node, nodeMap);
        const idx = Number(op.index ?? parent.childNodes.length);
        const refNode = parent.childNodes[idx] || null;
        parent.insertBefore(childEl, refNode);
        return;
      }
      case "svg_remove": {
        const target = nodeMap.get(String(op.target_id));
        if (!target) return;
        purgeSvgMap(target, nodeMap);
        target.parentNode?.removeChild(target);
        return;
      }
    }
  };

  const serializeSvg = () => {
    const clone = svgRoot.cloneNode(true);
    if (!clone.getAttribute("xmlns")) clone.setAttribute("xmlns", SVG_NS);
    return new XMLSerializer().serializeToString(clone);
  };

  const exportPngDataUrl = () =>
    new Promise((resolve, reject) => {
      const xml = serializeSvg();
      const blob = new Blob([xml], { type: "image/svg+xml;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const img = new window.Image();
      img.onload = () => {
        try {
          const vb = svgRoot.viewBox?.baseVal;
          const w = Number(svgRoot.getAttribute("width")) || vb?.width || 800;
          const h = Number(svgRoot.getAttribute("height")) || vb?.height || 500;
          const c = document.createElement("canvas");
          c.width = w;
          c.height = h;
          const ctx = c.getContext("2d");
          ctx.drawImage(img, 0, 0, w, h);
          URL.revokeObjectURL(url);
          resolve(c.toDataURL("image/png"));
        } catch (err) {
          URL.revokeObjectURL(url);
          reject(err);
        }
      };
      img.onerror = () => {
        URL.revokeObjectURL(url);
        reject(new Error("Failed to rasterize SVG to PNG."));
      };
      img.src = url;
    });

  let animNotifyCb = null;
  const tweenState = new Map(); // target_id -> { tx, ty, rotation, scale_x, scale_y, cx, cy }
  const tweenRunner = createTweenRunner(
    (targetId, values) => {
      const el = nodeMap.get(targetId);
      if (!el) return;
      const st = { ...(tweenState.get(targetId) || {}), ...values };
      tweenState.set(targetId, st);
      const tag = el.tagName?.toLowerCase();
      for (const [k, v] of Object.entries(values)) {
        if (k === "tx" || k === "ty" || k === "rotation" || k === "scale_x" || k === "scale_y") {
          continue;
        }
        if (k === "x" && (tag === "circle" || tag === "ellipse")) {
          el.setAttribute("cx", String(v));
        } else if (k === "y" && (tag === "circle" || tag === "ellipse")) {
          el.setAttribute("cy", String(v));
        } else {
          setSvgAttribute(el, k, v);
        }
      }
      if ("tx" in st || "ty" in st || "rotation" in st || "scale_x" in st || "scale_y" in st) {
        const parts = [];
        if (st.tx != null || st.ty != null) {
          parts.push(`translate(${Number(st.tx ?? 0)}, ${Number(st.ty ?? 0)})`);
        }
        if (st.rotation != null) {
          parts.push(`rotate(${Number(st.rotation)})`);
        }
        if (st.scale_x != null || st.scale_y != null) {
          parts.push(`scale(${Number(st.scale_x ?? 1)}, ${Number(st.scale_y ?? st.scale_x ?? 1)})`);
        }
        if (parts.length > 0) el.setAttribute("transform", parts.join(" "));
      }
    },
    (animId, status, endValues) => {
      animNotifyCb?.(animId, status, endValues);
    },
  );

  const startAnimation = (spec, onStatus) => {
    animNotifyCb = onStatus;
    tweenRunner.start(spec);
  };

  const controlAnimation = (animId, action) => {
    tweenRunner.control(animId, action);
  };

  const dispose = () => {
    disposed = true;
    pendingMoveEv = null;
    if (moveRafId) {
      cancelAnimationFrame(moveRafId);
      moveRafId = 0;
    }
    tweenRunner.dispose();
    tweenState.clear();
    svgRoot.removeEventListener("click", onClick);
    svgRoot.removeEventListener("dblclick", onDblClick);
    svgRoot.removeEventListener("pointerdown", onPointerDown);
    svgRoot.removeEventListener("pointerup", onPointerUp);
    svgRoot.removeEventListener("pointercancel", onPointerCancel);
    svgRoot.removeEventListener("pointermove", onPointerMove);
    svgRoot.removeEventListener("pointerover", onPointerOver);
    svgRoot.removeEventListener("pointerout", onPointerOut);
    svgRoot.removeEventListener("wheel", onWheel);
    svgRoot.removeEventListener("keydown", onKeyDown);
    svgRoot.removeEventListener("focusin", onFocusIn);
    svgRoot.removeEventListener("focusout", onFocusOut);
    nodeMap.clear();
    svgControllers.delete(rootVdomId);
  };

  controller = {
    svgRoot,
    applyPatch,
    startAnimation,
    controlAnimation,
    serializeSvg,
    exportPngDataUrl,
    dispose,
  };
  svgControllers.set(rootVdomId, controller);
  return controller;
}

export function getSvgController(rootVdomId) {
  return svgControllers.get(rootVdomId) || null;
}

export function disposeSvg(rootVdomId) {
  svgControllers.get(rootVdomId)?.dispose();
}
