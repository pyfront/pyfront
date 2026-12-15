// Lazy-loaded internal PyFront Canvas 2D browser rendering engine.
// Manages HiDPI scaling, cached offscreen layers, Path2D, gradients, images, animations, and coalesced pointer events.

import { createTweenRunner } from "./anim.js";

const imageCache = new Map(); // src -> { img, loaded }
const canvasControllers = new Map(); // nodeId -> controller

function resolvePaint(ctx, paint) {
  if (paint == null) return null;
  if (typeof paint === "string") return paint;
  if (typeof paint === "object") {
    let grad;
    if (paint.kind === "linear") {
      grad = ctx.createLinearGradient(paint.x0, paint.y0, paint.x1, paint.y1);
    } else if (paint.kind === "radial") {
      grad = ctx.createRadialGradient(paint.x0, paint.y0, paint.r0, paint.x1, paint.y1, paint.r1);
    }
    if (grad && Array.isArray(paint.stops)) {
      for (const [pos, col] of paint.stops) {
        grad.addColorStop(Number(pos), String(col));
      }
      return grad;
    }
  }
  return "#000000";
}

const path2DCache = new Map(); // d -> Path2D (bounded)

function buildPath2D(cmd) {
  if (cmd.d) {
    let cached = path2DCache.get(cmd.d);
    if (!cached) {
      cached = new Path2D(cmd.d);
      if (path2DCache.size >= 512) {
        const oldest = path2DCache.keys().next().value;
        path2DCache.delete(oldest);
      }
      path2DCache.set(cmd.d, cached);
    }
    return cached;
  }
  const p = new Path2D();
  for (const seg of cmd.segs || []) {
    const op = seg[0];
    if (op === "M") p.moveTo(seg[1], seg[2]);
    else if (op === "L") p.lineTo(seg[1], seg[2]);
    else if (op === "C") p.bezierCurveTo(seg[1], seg[2], seg[3], seg[4], seg[5], seg[6]);
    else if (op === "Q") p.quadraticCurveTo(seg[1], seg[2], seg[3], seg[4]);
    else if (op === "A") p.arc(seg[1], seg[2], seg[3], seg[4], seg[5], Boolean(seg[6]));
    else if (op === "Z") p.closePath();
  }
  return p;
}

function applyClip(ctx, clipCmd) {
  if (!clipCmd) return;
  ctx.beginPath();
  if (clipCmd.cmd === "rect") {
    if (clipCmd.r > 0 && typeof ctx.roundRect === "function") {
      ctx.roundRect(clipCmd.x, clipCmd.y, clipCmd.w, clipCmd.h, clipCmd.r);
    } else {
      ctx.rect(clipCmd.x, clipCmd.y, clipCmd.w, clipCmd.h);
    }
  } else if (clipCmd.cmd === "circle") {
    ctx.arc(clipCmd.x, clipCmd.y, Math.max(0, clipCmd.r), 0, Math.PI * 2);
  } else if (clipCmd.cmd === "path") {
    ctx.clip(buildPath2D(clipCmd));
    return;
  }
  ctx.clip();
}

function drawCommand(ctx, cmd, scheduleRedraw) {
  ctx.save();
  if (cmd.opacity != null && cmd.opacity !== 1) {
    ctx.globalAlpha *= Number(cmd.opacity);
  }
  if (cmd.blend) {
    ctx.globalCompositeOperation = cmd.blend;
  }
  if (Array.isArray(cmd.transform)) {
    const [tx, ty, rad, sx, sy, ox, oy] = cmd.transform;
    ctx.translate(tx + ox, ty + oy);
    if (rad) ctx.rotate(rad);
    if (sx !== 1 || sy !== 1) ctx.scale(sx, sy);
    ctx.translate(-ox, -oy);
  }
  if (cmd.clip) {
    applyClip(ctx, cmd.clip);
  }
  if (cmd.shadow) {
    ctx.shadowColor = cmd.shadow.color;
    ctx.shadowBlur = cmd.shadow.blur;
    ctx.shadowOffsetX = cmd.shadow.ox;
    ctx.shadowOffsetY = cmd.shadow.oy;
  }

  switch (cmd.cmd) {
    case "group": {
      for (const ch of cmd.children || []) {
        drawCommand(ctx, ch, scheduleRedraw);
      }
      break;
    }
    case "rect": {
      ctx.beginPath();
      if (cmd.r > 0 && typeof ctx.roundRect === "function") {
        ctx.roundRect(cmd.x, cmd.y, cmd.w, cmd.h, cmd.r);
      } else {
        ctx.rect(cmd.x, cmd.y, cmd.w, cmd.h);
      }
      if (cmd.fill != null) {
        ctx.fillStyle = resolvePaint(ctx, cmd.fill);
        ctx.fill();
      }
      if (cmd.stroke != null) {
        if (cmd.dash) ctx.setLineDash(cmd.dash);
        ctx.strokeStyle = resolvePaint(ctx, cmd.stroke);
        ctx.lineWidth = cmd.sw ?? 1;
        ctx.stroke();
      }
      break;
    }
    case "circle": {
      ctx.beginPath();
      ctx.arc(cmd.x, cmd.y, Math.max(0, cmd.r), 0, Math.PI * 2);
      if (cmd.fill != null) {
        ctx.fillStyle = resolvePaint(ctx, cmd.fill);
        ctx.fill();
      }
      if (cmd.stroke != null) {
        ctx.strokeStyle = resolvePaint(ctx, cmd.stroke);
        ctx.lineWidth = cmd.sw ?? 1;
        ctx.stroke();
      }
      break;
    }
    case "ellipse": {
      ctx.beginPath();
      ctx.ellipse(cmd.x, cmd.y, Math.max(0, cmd.rx), Math.max(0, cmd.ry), 0, 0, Math.PI * 2);
      if (cmd.fill != null) {
        ctx.fillStyle = resolvePaint(ctx, cmd.fill);
        ctx.fill();
      }
      if (cmd.stroke != null) {
        ctx.strokeStyle = resolvePaint(ctx, cmd.stroke);
        ctx.lineWidth = cmd.sw ?? 1;
        ctx.stroke();
      }
      break;
    }
    case "line": {
      ctx.beginPath();
      ctx.moveTo(cmd.x1, cmd.y1);
      ctx.lineTo(cmd.x2, cmd.y2);
      ctx.lineCap = cmd.cap || "round";
      if (cmd.dash) ctx.setLineDash(cmd.dash);
      ctx.strokeStyle = resolvePaint(ctx, cmd.stroke);
      ctx.lineWidth = cmd.sw ?? 2;
      ctx.stroke();
      break;
    }
    case "polyline": {
      const pts = cmd.pts || [];
      if (pts.length > 0) {
        ctx.beginPath();
        ctx.moveTo(pts[0][0], pts[0][1]);
        for (let i = 1; i < pts.length; i++) ctx.lineTo(pts[i][0], pts[i][1]);
        if (cmd.closed) ctx.closePath();
        if (cmd.fill != null) {
          ctx.fillStyle = resolvePaint(ctx, cmd.fill);
          ctx.fill();
        }
        if (cmd.stroke != null) {
          ctx.lineCap = cmd.cap || "round";
          ctx.lineJoin = cmd.join || "round";
          ctx.strokeStyle = resolvePaint(ctx, cmd.stroke);
          ctx.lineWidth = cmd.sw ?? 2;
          ctx.stroke();
        }
      }
      break;
    }
    case "path": {
      const p2d = buildPath2D(cmd);
      if (cmd.fill != null) {
        ctx.fillStyle = resolvePaint(ctx, cmd.fill);
        ctx.fill(p2d);
      }
      if (cmd.stroke != null) {
        ctx.lineCap = cmd.cap || "round";
        ctx.lineJoin = cmd.join || "round";
        ctx.strokeStyle = resolvePaint(ctx, cmd.stroke);
        ctx.lineWidth = cmd.sw ?? 1.5;
        ctx.stroke(p2d);
      }
      break;
    }
    case "text": {
      ctx.font = cmd.font || "16px sans-serif";
      ctx.textAlign = cmd.align || "left";
      ctx.textBaseline = cmd.baseline || "alphabetic";
      if (cmd.fill != null) {
        ctx.fillStyle = resolvePaint(ctx, cmd.fill);
        if (cmd.mw != null) ctx.fillText(cmd.text, cmd.x, cmd.y, cmd.mw);
        else ctx.fillText(cmd.text, cmd.x, cmd.y);
      }
      if (cmd.stroke != null) {
        ctx.strokeStyle = resolvePaint(ctx, cmd.stroke);
        ctx.lineWidth = cmd.sw ?? 1;
        if (cmd.mw != null) ctx.strokeText(cmd.text, cmd.x, cmd.y, cmd.mw);
        else ctx.strokeText(cmd.text, cmd.x, cmd.y);
      }
      break;
    }
    case "image": {
      if (cmd.src) {
        let entry = imageCache.get(cmd.src);
        if (!entry) {
          const img = new window.Image();
          entry = { img, loaded: false };
          img.onload = () => {
            entry.loaded = true;
            scheduleRedraw();
          };
          img.src = cmd.src;
          imageCache.set(cmd.src, entry);
        }
        if (entry.loaded && entry.img.naturalWidth > 0) {
          const w = cmd.w ?? entry.img.naturalWidth;
          const h = cmd.h ?? entry.img.naturalHeight;
          ctx.drawImage(entry.img, cmd.x, cmd.y, w, h);
        }
      }
      break;
    }
    case "bulk_rects": {
      const data = cmd.data || [];
      const palette = cmd.palette || ["#8B5CF6"];
      const plen = palette.length || 1;
      for (let c = 0; c < plen; c++) {
        ctx.fillStyle = palette[c];
        ctx.beginPath();
        for (let i = 0; i < data.length; i += 5) {
          if (data[i + 4] === c) {
            ctx.rect(data[i], data[i + 1], data[i + 2], data[i + 3]);
          }
        }
        ctx.fill();
      }
      break;
    }
  }
  ctx.restore();
}

export function attachCanvas(canvasEl, nodeId, forwardEvent) {
  let controller = canvasControllers.get(nodeId);
  if (controller) return controller;

  const layerSurfaces = new Map(); // layerId -> { canvas, commands }
  const activeTweens = new Map(); // targetNodeId -> { prop: value }
  let lastPayload = null;
  let lastMoveSent = 0;
  let pendingMoveEv = null;
  let moveRafId = 0;
  let disposed = false;

  const applyCmdOverrides = (cmd) => {
    const ov = activeTweens.get(cmd.id);
    if (!ov) return cmd;
    const cloned = { ...cmd };
    if (ov.x != null) cloned.x = ov.x;
    if (ov.y != null) cloned.y = ov.y;
    if (ov.opacity != null) cloned.opacity = ov.opacity;
    if (ov.fill != null) cloned.fill = ov.fill;
    if (ov.stroke != null) cloned.stroke = ov.stroke;
    if (ov.tx != null || ov.ty != null || ov.rotation != null || ov.scale_x != null || ov.scale_y != null) {
      const base = Array.isArray(cmd.transform) ? [...cmd.transform] : [0, 0, 0, 1, 1, 0, 0];
      if (ov.tx != null) base[0] = Number(ov.tx);
      if (ov.ty != null) base[1] = Number(ov.ty);
      if (ov.rotation != null) base[2] = (Number(ov.rotation) * Math.PI) / 180;
      if (ov.scale_x != null) base[3] = Number(ov.scale_x);
      if (ov.scale_y != null) base[4] = Number(ov.scale_y);
      cloned.transform = base;
    }
    return cloned;
  };

  const toLogicalCoords = (ev) => {
    const rect = canvasEl.getBoundingClientRect();
    const lw = lastPayload?.width || canvasEl.width || 800;
    const lh = lastPayload?.height || canvasEl.height || 500;
    const scaleX = rect.width > 0 ? lw / rect.width : 1;
    const scaleY = rect.height > 0 ? lh / rect.height : 1;
    return {
      x: (ev.clientX - rect.left) * scaleX,
      y: (ev.clientY - rect.top) * scaleY,
    };
  };

  const emitPointer = (name, ev) => {
    const pos = toLogicalCoords(ev);
    forwardEvent(nodeId, {
      name,
      x: pos.x,
      y: pos.y,
      client_x: ev.clientX ?? 0,
      client_y: ev.clientY ?? 0,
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
      const throttle = lastPayload?.throttle_ms ?? 16;
      const now = performance.now();
      if (throttle > 0 && now - lastMoveSent < throttle) {
        scheduleMoveFlush();
        return;
      }
      const nextEv = pendingMoveEv;
      pendingMoveEv = null;
      lastMoveSent = now;
      emitPointer("pointermove", nextEv);
    });
  };

  canvasEl.tabIndex = 0;
  canvasEl.style.touchAction = "none";

  const onPointerDown = (ev) => {
    canvasEl.focus({ preventScroll: true });
    try { canvasEl.setPointerCapture?.(ev.pointerId); } catch {}
    emitPointer("pointerdown", ev);
  };
  const onPointerMove = (ev) => {
    pendingMoveEv = ev;
    scheduleMoveFlush();
  };
  const onPointerUp = (ev) => {
    flushPendingMove();
    try { canvasEl.releasePointerCapture?.(ev.pointerId); } catch {}
    emitPointer("pointerup", ev);
  };
  const onPointerCancel = (ev) => {
    flushPendingMove();
    try { canvasEl.releasePointerCapture?.(ev.pointerId); } catch {}
    emitPointer("pointercancel", ev);
  };
  const onClick = (ev) => emitPointer("click", ev);
  const onDblClick = (ev) => emitPointer("dblclick", ev);
  const onPointerLeave = (ev) => emitPointer("pointerleave", ev);
  const onWheel = (ev) => {
    const pos = toLogicalCoords(ev);
    forwardEvent(nodeId, {
      name: "wheel",
      x: pos.x,
      y: pos.y,
      delta_x: ev.deltaX,
      delta_y: ev.deltaY,
      ctrl_key: Boolean(ev.ctrlKey),
      shift_key: Boolean(ev.shiftKey),
      timestamp: Number(ev.timeStamp ?? performance.now()),
    });
  };
  const onKeyDown = (ev) => {
    forwardEvent(nodeId, {
      name: "keydown",
      key: ev.key,
      code: ev.code,
      shift_key: Boolean(ev.shiftKey),
      ctrl_key: Boolean(ev.ctrlKey),
      alt_key: Boolean(ev.altKey),
      meta_key: Boolean(ev.metaKey),
      timestamp: Number(ev.timeStamp ?? performance.now()),
    });
  };

  canvasEl.addEventListener("pointerdown", onPointerDown);
  canvasEl.addEventListener("pointermove", onPointerMove);
  canvasEl.addEventListener("pointerup", onPointerUp);
  canvasEl.addEventListener("pointercancel", onPointerCancel);
  canvasEl.addEventListener("click", onClick);
  canvasEl.addEventListener("dblclick", onDblClick);
  canvasEl.addEventListener("pointerleave", onPointerLeave);
  canvasEl.addEventListener("wheel", onWheel, { passive: true });
  canvasEl.addEventListener("keydown", onKeyDown);

  const render = (payload) => {
    lastPayload = payload;
    const lw = Math.max(1, Number(payload.width || 800));
    const lh = Math.max(1, Number(payload.height || 500));
    const dpr = payload.high_dpi ? (window.devicePixelRatio || 1) : 1;
    const pw = Math.round(lw * dpr);
    const ph = Math.round(lh * dpr);

    if (canvasEl.width !== pw || canvasEl.height !== ph) {
      canvasEl.width = pw;
      canvasEl.height = ph;
    }
    if (payload.responsive) {
      canvasEl.style.width = "100%";
      canvasEl.style.height = "auto";
      canvasEl.style.aspectRatio = `${lw} / ${lh}`;
    } else {
      canvasEl.style.width = `${lw}px`;
      canvasEl.style.height = `${lh}px`;
    }

    const ctx = canvasEl.getContext("2d");
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, lw, lh);
    if (payload.background) {
      ctx.fillStyle = payload.background;
      ctx.fillRect(0, 0, lw, lh);
    }

    const scheduleRedraw = () => {
      if (!lastPayload) return;
      for (const ly of lastPayload.layers || []) ly.dirty = true;
      render(lastPayload);
    };

    const vp = payload.viewport || { zoom: 1, pan_x: 0, pan_y: 0 };
    const vpZoom = Number(vp.zoom ?? 1);
    const vpPanX = Number(vp.pan_x ?? 0);
    const vpPanY = Number(vp.pan_y ?? 0);
    const hasVp = vpZoom !== 1 || vpPanX !== 0 || vpPanY !== 0;

    const drawLayerCmds = (targetCtx, cmds) => {
      for (const cmd of cmds) {
        drawCommand(targetCtx, activeTweens.size > 0 ? applyCmdOverrides(cmd) : cmd, scheduleRedraw);
      }
    };

    const seenLayers = new Set();
    for (const ly of payload.layers || []) {
      seenLayers.add(ly.id);
      if (!ly.visible) continue;
      const worldSpace = ly.world_space !== false;

      if (ly.cache && activeTweens.size === 0) {
        let entry = layerSurfaces.get(ly.id);
        if (!entry) {
          const off = document.createElement("canvas");
          entry = { canvas: off };
          layerSurfaces.set(ly.id, entry);
        }
        if (entry.canvas.width !== pw || entry.canvas.height !== ph) {
          entry.canvas.width = pw;
          entry.canvas.height = ph;
          ly.dirty = true;
        }
        if (ly.dirty && Array.isArray(ly.commands)) {
          const lctx = entry.canvas.getContext("2d");
          lctx.setTransform(dpr, 0, 0, dpr, 0, 0);
          lctx.clearRect(0, 0, lw, lh);
          drawLayerCmds(lctx, ly.commands);
        }
        ctx.save();
        ctx.globalAlpha = Number(ly.opacity ?? 1);
        if (worldSpace && hasVp) {
          ctx.translate(vpPanX, vpPanY);
          ctx.scale(vpZoom, vpZoom);
        }
        ctx.drawImage(entry.canvas, 0, 0, lw, lh);
        ctx.restore();
      } else {
        ctx.save();
        ctx.globalAlpha = Number(ly.opacity ?? 1);
        if (worldSpace && hasVp) {
          ctx.translate(vpPanX, vpPanY);
          ctx.scale(vpZoom, vpZoom);
        }
        drawLayerCmds(ctx, ly.commands || []);
        ctx.restore();
      }
    }

    for (const lid of Array.from(layerSurfaces.keys())) {
      if (!seenLayers.has(lid)) layerSurfaces.delete(lid);
    }
  };

  let animNotifyCb = null;
  const tweenRunner = createTweenRunner(
    (targetId, values) => {
      activeTweens.set(targetId, { ...(activeTweens.get(targetId) || {}), ...values });
      if (lastPayload) render(lastPayload);
    },
    (animId, status, endValues) => {
      for (const twMap of activeTweens.values()) {
        // Leave visual override until Python sync overwrites or cleared on next payload
      }
      if (status === "cancelled") {
        activeTweens.clear();
        if (lastPayload) render(lastPayload);
      }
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

  const toDataUrl = (mimeType = "image/png", quality = 0.92) =>
    canvasEl.toDataURL(mimeType, quality);

  const dispose = () => {
    disposed = true;
    pendingMoveEv = null;
    if (moveRafId) {
      cancelAnimationFrame(moveRafId);
      moveRafId = 0;
    }
    tweenRunner.dispose();
    activeTweens.clear();
    canvasEl.removeEventListener("pointerdown", onPointerDown);
    canvasEl.removeEventListener("pointermove", onPointerMove);
    canvasEl.removeEventListener("pointerup", onPointerUp);
    canvasEl.removeEventListener("pointercancel", onPointerCancel);
    canvasEl.removeEventListener("click", onClick);
    canvasEl.removeEventListener("dblclick", onDblClick);
    canvasEl.removeEventListener("pointerleave", onPointerLeave);
    canvasEl.removeEventListener("wheel", onWheel);
    canvasEl.removeEventListener("keydown", onKeyDown);
    layerSurfaces.clear();
    canvasControllers.delete(nodeId);
  };

  controller = { render, startAnimation, controlAnimation, toDataUrl, dispose };
  canvasControllers.set(nodeId, controller);
  return controller;
}

export function getCanvasController(nodeId) {
  return canvasControllers.get(nodeId) || null;
}

export function disposeCanvas(nodeId) {
  canvasControllers.get(nodeId)?.dispose();
}
