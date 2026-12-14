// Shared PyFront 2D Animation Tween Runner for Canvas & SVG bridges.
// Executes interpolation in browser requestAnimationFrame with zero per-frame Worker round trips.

function parseHexOrRgb(raw) {
  if (typeof raw !== "string") return null;
  const s = raw.trim();
  if (s.startsWith("#")) {
    let hex = s.slice(1);
    if (hex.length === 3 || hex.length === 4) {
      hex = hex
        .split("")
        .map((c) => c + c)
        .join("");
    }
    if (hex.length === 6) hex += "ff";
    if (hex.length !== 8) return null;
    const n = Number.parseInt(hex, 16);
    if (Number.isNaN(n)) return null;
    return [(n >>> 24) & 255, (n >>> 16) & 255, (n >>> 8) & 255, (n & 255) / 255];
  }
  const m = s.match(/^rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)(?:\s*,\s*([\d.]+))?\s*\)$/i);
  if (!m) return null;
  return [Number(m[1]), Number(m[2]), Number(m[3]), m[4] == null ? 1 : Number(m[4])];
}

function lerpColor(a, b, t) {
  const r = Math.round(a[0] + (b[0] - a[0]) * t);
  const g = Math.round(a[1] + (b[1] - a[1]) * t);
  const bl = Math.round(a[2] + (b[2] - a[2]) * t);
  const al = a[3] + (b[3] - a[3]) * t;
  if (al >= 0.999) {
    return `#${[r, g, bl].map((v) => Math.max(0, Math.min(255, v)).toString(16).padStart(2, "0")).join("")}`;
  }
  return `rgba(${r}, ${g}, ${bl}, ${Math.max(0, Math.min(1, al)).toFixed(3)})`;
}

function evalEasing(name, t) {
  const u = Math.max(0, Math.min(1, t));
  if (name === "ease_in") return u * u * u;
  if (name === "ease_out") {
    const inv = 1 - u;
    return 1 - inv * inv * inv;
  }
  if (name === "ease_in_out") {
    return u < 0.5 ? 4 * u * u * u : 1 - Math.pow(-2 * u + 2, 3) / 2;
  }
  if (name === "ease_out_back") {
    const c1 = 1.70158;
    const c3 = c1 + 1;
    return 1 + c3 * Math.pow(u - 1, 3) + c1 * Math.pow(u - 1, 2);
  }
  return u;
}

export function prefersReducedMotion() {
  return typeof window !== "undefined" && Boolean(window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches);
}

export function createTweenRunner(onFrameApply, onStatus) {
  const tweens = new Map(); // anim_id -> tween state
  let rafId = 0;

  const evalTween = (tw, now) => {
    const startAt = tw.startedAt + tw.delayMs;
    if (now < startAt) return false;
    const dur = Math.max(1, tw.durationMs);
    const totalElapsed = now - startAt;
    const rawCycle = Math.floor(totalElapsed / dur);
    const maxRepeats = tw.repeat < 0 ? Number.POSITIVE_INFINITY : Math.max(1, tw.repeat);
    const finished = rawCycle >= maxRepeats;
    let progress = finished ? 1 : (totalElapsed % dur) / dur;
    if (!finished && tw.alternate && rawCycle % 2 === 1) {
      progress = 1 - progress;
    } else if (finished && tw.alternate && maxRepeats % 2 === 0) {
      progress = 0;
    }
    const eased = evalEasing(tw.easing, progress);
    const values = {};
    for (const [prop, pair] of Object.entries(tw.props)) {
      if (pair.isColor) {
        values[prop] = lerpColor(pair.fromRgba, pair.toRgba, eased);
      } else {
        values[prop] = pair.from + (pair.to - pair.from) * eased;
      }
    }
    onFrameApply(tw.targetId, values, tw);
    return finished;
  };

  const step = (now) => {
    rafId = 0;
    const done = [];
    for (const tw of tweens.values()) {
      if (tw.paused) continue;
      if (evalTween(tw, now)) done.push(tw);
    }
    for (const tw of done) {
      tweens.delete(tw.animId);
      const endValues = {};
      for (const [p, pair] of Object.entries(tw.props)) {
        endValues[p] = pair.toRaw;
      }
      onStatus?.(tw.animId, "finished", endValues);
    }
    if (Array.from(tweens.values()).some((t) => !t.paused)) {
      rafId = requestAnimationFrame(step);
    }
  };

  const ensureLoop = () => {
    if (!rafId && Array.from(tweens.values()).some((t) => !t.paused)) {
      rafId = requestAnimationFrame(step);
    }
  };

  const start = (spec) => {
    const props = {};
    for (const [k, pair] of Object.entries(spec.props || {})) {
      const [fromRaw, toRaw] = pair;
      const cA = parseHexOrRgb(fromRaw);
      const cB = parseHexOrRgb(toRaw);
      if (cA && cB) {
        props[k] = { isColor: true, fromRgba: cA, toRgba: cB, fromRaw, toRaw };
      } else {
        props[k] = { isColor: false, from: Number(fromRaw), to: Number(toRaw), fromRaw, toRaw };
      }
    }
    if (spec.respect_reduced_motion !== false && prefersReducedMotion()) {
      const endValues = {};
      for (const [k, pair] of Object.entries(props)) endValues[k] = pair.toRaw;
      onFrameApply(String(spec.target_id), endValues, spec);
      onStatus?.(String(spec.anim_id), "finished", endValues);
      return;
    }
    const tw = {
      animId: String(spec.anim_id),
      targetId: String(spec.target_id),
      durationMs: Math.max(1, Number(spec.duration_ms ?? 300)),
      delayMs: Math.max(0, Number(spec.delay_ms ?? 0)),
      easing: String(spec.easing || "ease_out"),
      repeat: Number(spec.repeat ?? 1),
      alternate: Boolean(spec.alternate),
      props,
      startedAt: performance.now(),
      pausedAt: 0,
      paused: false,
    };
    tweens.set(tw.animId, tw);
    ensureLoop();
  };

  const control = (animId, action) => {
    const tw = tweens.get(String(animId));
    if (!tw) return;
    if (action === "pause" && !tw.paused) {
      tw.paused = true;
      tw.pausedAt = performance.now();
    } else if (action === "resume" && tw.paused) {
      const delta = performance.now() - tw.pausedAt;
      tw.startedAt += delta;
      tw.paused = false;
      ensureLoop();
    } else if (action === "cancel") {
      tweens.delete(tw.animId);
      onStatus?.(tw.animId, "cancelled", null);
    }
  };

  const dispose = () => {
    if (rafId) cancelAnimationFrame(rafId);
    rafId = 0;
    tweens.clear();
  };

  return { start, control, dispose, hasActive: () => tweens.size > 0 };
}
