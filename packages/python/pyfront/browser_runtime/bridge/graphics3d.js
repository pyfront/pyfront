// Internal PyFront Three.js WebGL2/WebGL Renderer Bridge (Phases H4.0–H4.6).
// Application developers write Python; Three.js stays encapsulated on the main thread.

const controllers = new Map(); // viewId -> controller
let threeMod = null;
let threePromise = null;
let orbitModPromise = null;
let transformModPromise = null;
let gltfModPromise = null;

function getThreeBaseUrl() {
  const meta = document.querySelector('meta[name="pf-three-url"]')?.getAttribute("content");
  return (meta || "/_pyfront/three/0.187.0").replace(/\/+$/, "");
}

async function loadThree() {
  if (threeMod) return { THREE: threeMod, loadMs: 0 };
  const t0 = performance.now();
  if (!threePromise) {
    const url = `${getThreeBaseUrl()}/build/three.module.js`;
    threePromise = import(url).then((mod) => {
      threeMod = mod;
      return mod;
    });
  }
  const THREE = await threePromise;
  return { THREE, loadMs: performance.now() - t0 };
}

function loadOrbitControls() {
  if (!orbitModPromise) {
    orbitModPromise = import(`${getThreeBaseUrl()}/examples/jsm/controls/OrbitControls.js`);
  }
  return orbitModPromise;
}

function loadTransformControls() {
  if (!transformModPromise) {
    transformModPromise = import(`${getThreeBaseUrl()}/examples/jsm/controls/TransformControls.js`);
  }
  return transformModPromise;
}

function loadGLTFLoader() {
  if (!gltfModPromise) {
    gltfModPromise = import(`${getThreeBaseUrl()}/examples/jsm/loaders/GLTFLoader.js`);
  }
  return gltfModPromise;
}

function getRegistry() {
  if (!window.__PYFRONT_3D__) {
    window.__PYFRONT_3D__ = {};
  }
  return window.__PYFRONT_3D__;
}

function getInspectRegistry() {
  if (!window.__PYFRONT_3D_INSPECT__) {
    window.__PYFRONT_3D_INSPECT__ = {};
  }
  return window.__PYFRONT_3D_INSPECT__;
}

function showFallback(hostEl, message) {
  hostEl.innerHTML = "";
  const box = document.createElement("div");
  box.className = "pf-3d-fallback";
  box.setAttribute("role", "alert");
  const title = document.createElement("strong");
  title.textContent = "3D WebGL Viewport Unavailable";
  const detail = document.createElement("span");
  detail.textContent = String(message || "WebGL initialization failed.");
  box.append(title, detail);
  hostEl.appendChild(box);
}

export function attachView3D(hostEl, viewId, initialSpec, forwardEvent) {
  const existing = controllers.get(viewId);
  if (existing) existing.dispose();

  hostEl.classList.add("pf-view3d-host");
  const spec = initialSpec || {};
  const initW = Math.max(1, Number(spec.width || 640));
  const initH = Math.max(1, Number(spec.height || 400));
  if (spec.responsive) {
    hostEl.style.width = hostEl.style.width || "100%";
    hostEl.style.height = hostEl.style.height || `${initH}px`;
  } else {
    hostEl.style.width = `${initW}px`;
    hostEl.style.height = `${initH}px`;
  }

  const canvas = document.createElement("canvas");
  canvas.className = "pf-view3d-canvas";
  canvas.style.display = "block";
  canvas.style.width = "100%";
  canvas.style.height = "100%";
  hostEl.innerHTML = "";
  hostEl.appendChild(canvas);

  const objectMap = new Map();
  const geometryMap = new Map();
  const geometryRefs = new Map();
  const materialMap = new Map();
  const materialRefs = new Map();
  const textureMap = new Map();
  const textureRefs = new Map();
  const pendingBinary = new Map();
  const pendingTextureBytes = new Map();
  const pendingInstances = new Map();
  const pendingGltf = new Map();
  const pendingGltfWaiters = new Map();
  const modelRuntimes = new Map(); // objId -> { mixer, clips, activeAction, status, error, animations }
  const animRuntimes = new Map(); // animId -> runtime animation state
  let sceneEnvTexId = null;

  const ctrlState = {
    initialized: false,
    threeVersion: "0.187.0",
    webglVersion: 0,
    drawCalls: 0,
    triangles: 0,
    geometries: 0,
    textures: 0,
    materials: 0,
    objectCount: 0,
    width: initW,
    height: initH,
    aspect: initW / initH,
    demandRenders: 0,
    paused: false,
    contextLost: false,
    disposed: false,
    error: null,
    loadThreeMs: 0,
    webglInitMs: 0,
    firstRenderMs: 0,
    lastPatchStats: {
      lookupMutateMs: 0,
      renderExecMs: 0,
      applyToRenderMs: 0,
    },
  };
  getRegistry()[viewId] = ctrlState;

  let THREE = null;
  let renderer = null;
  let scene = null;
  let camera = null;
  let orbitCtrl = null;
  let orbitSpec = spec.orbit_controls || null;
  let orbitDragging = false;
  let orbitDampFrames = 0;
  let lastOrbitSyncMs = 0;
  let transformCtrl = null;
  let transformSpec = spec.transform_controls || null;
  let pointerBound = false;
  let pointerDownPos = null;
  let hoveredObjectId = null;
  let lastHoverEmitMs = 0;
  const hoverThrottleMs = Number(spec.hover_throttle_ms ?? 40);

  let rafId = 0;
  let loopId = 0;
  let lastLoopMs = 0;
  let resizeObs = null;
  let readyEmitted = false;
  const queuedOps = [];

  const getToneMappingName = () => {
    if (!renderer || !THREE) return "aces";
    const tm = renderer.toneMapping;
    if (tm === THREE.NoToneMapping) return "none";
    if (tm === THREE.LinearToneMapping) return "linear";
    if (tm === THREE.ReinhardToneMapping) return "reinhard";
    if (tm === THREE.CineonToneMapping) return "cineon";
    if (THREE.NeutralToneMapping !== undefined && tm === THREE.NeutralToneMapping) return "neutral";
    return "aces";
  };

  getInspectRegistry()[viewId] = {
    getObjectRef: (objId) => objectMap.get(objId) || null,
    getObjectState: (objId) => {
      const obj = objectMap.get(objId);
      if (!obj || !THREE) return null;
      obj.updateWorldMatrix(true, false);
      const wp = new THREE.Vector3();
      const wq = new THREE.Quaternion();
      const ws = new THREE.Vector3();
      obj.matrixWorld.decompose(wp, wq, ws);
      return {
        id: objId,
        kind: obj.type,
        visible: obj.visible,
        castShadow: Boolean(obj.castShadow),
        receiveShadow: Boolean(obj.receiveShadow),
        parentPfId: obj.parent?.userData?.pfId ?? null,
        childPfIds: (obj.children || []).map((c) => c.userData?.pfId ?? null),
        position: [obj.position.x, obj.position.y, obj.position.z],
        rotation: [obj.rotation.x, obj.rotation.y, obj.rotation.z],
        quaternion: [obj.quaternion.x, obj.quaternion.y, obj.quaternion.z, obj.quaternion.w],
        scale: [obj.scale.x, obj.scale.y, obj.scale.z],
        worldPosition: [wp.x, wp.y, wp.z],
        worldQuaternion: [wq.x, wq.y, wq.z, wq.w],
        worldScale: [ws.x, ws.y, ws.z],
        geometryId: obj.geometry?.userData?.pfId ?? null,
        materialId: obj.material?.userData?.pfId ?? null,
      };
    },
    getMaterialState: (matId) => {
      const mat = materialMap.get(matId);
      if (!mat) return null;
      return {
        id: matId,
        type: mat.type,
        color: mat.color ? `#${mat.color.getHexString()}` : null,
        specular: mat.specular ? `#${mat.specular.getHexString()}` : null,
        shininess: mat.shininess ?? null,
        emissive: mat.emissive ? `#${mat.emissive.getHexString()}` : null,
        emissiveIntensity: mat.emissiveIntensity ?? null,
        roughness: mat.roughness ?? null,
        metalness: mat.metalness ?? null,
        opacity: mat.opacity,
        transparent: Boolean(mat.transparent),
        alphaTest: mat.alphaTest ?? 0,
        wireframe: Boolean(mat.wireframe),
        flatShading: Boolean(mat.flatShading),
        depthWrite: Boolean(mat.depthWrite),
        depthTest: Boolean(mat.depthTest),
        visible: Boolean(mat.visible),
        side: mat.side,
        textures: { ...(mat.userData?.pfTexIds || {}) },
      };
    },
    getLightState: (lightId) => {
      const light = objectMap.get(lightId);
      if (!light) return null;
      return {
        id: lightId,
        type: light.type,
        color: light.color ? `#${light.color.getHexString()}` : null,
        groundColor: light.groundColor ? `#${light.groundColor.getHexString()}` : null,
        intensity: light.intensity,
        position: [light.position.x, light.position.y, light.position.z],
        target: light.target
          ? [light.target.position.x, light.target.position.y, light.target.position.z]
          : null,
        castShadow: Boolean(light.castShadow),
        shadowMapSize: light.shadow ? [light.shadow.mapSize.x, light.shadow.mapSize.y] : null,
        angle: light.angle ?? null,
        penumbra: light.penumbra ?? null,
        distance: light.distance ?? null,
        decay: light.decay ?? null,
        visible: Boolean(light.visible),
      };
    },
    getSceneEnvState: () => {
      if (!scene || !renderer) return null;
      let fogKind = null;
      if (scene.fog?.isFog) fogKind = "linear";
      else if (scene.fog?.isFogExp2) fogKind = "exp2";
      return {
        background: scene.background ? `#${scene.background.getHexString()}` : null,
        fogKind,
        fogColor: scene.fog ? `#${scene.fog.color.getHexString()}` : null,
        fogNear: scene.fog?.near ?? null,
        fogFar: scene.fog?.far ?? null,
        fogDensity: scene.fog?.density ?? null,
        shadowsEnabled: Boolean(renderer.shadowMap?.enabled),
        toneMapping: getToneMappingName(),
        toneMappingExposure: renderer.toneMappingExposure,
      };
    },
    getCameraState: () => {
      if (!camera) return null;
      return {
        type: camera.isOrthographicCamera ? "orthographic" : "perspective",
        fov: camera.fov ?? null,
        left: camera.left ?? null,
        right: camera.right ?? null,
        top: camera.top ?? null,
        bottom: camera.bottom ?? null,
        zoom: camera.zoom,
        near: camera.near,
        far: camera.far,
        position: [camera.position.x, camera.position.y, camera.position.z],
        target: camera.userData?.pfTarget ? [...camera.userData.pfTarget] : [0, 0, 0],
      };
    },
    getOrbitControlsState: () => {
      if (!orbitCtrl) return null;
      return {
        enabled: orbitCtrl.enabled,
        enableDamping: orbitCtrl.enableDamping,
        autoRotate: orbitCtrl.autoRotate,
        target: [orbitCtrl.target.x, orbitCtrl.target.y, orbitCtrl.target.z],
        minDistance: orbitCtrl.minDistance,
        maxDistance: orbitCtrl.maxDistance,
      };
    },
    getTransformControlsState: () => {
      if (!transformCtrl) return null;
      return {
        enabled: transformCtrl.enabled,
        mode: transformCtrl.mode,
        space: transformCtrl.space,
        attachedId: transformCtrl.object?.userData?.pfId ?? null,
      };
    },
    getModelState: (objId) => {
      const m = modelRuntimes.get(objId);
      return m
        ? {
            status: m.status,
            error: m.error,
            animations: [...(m.animations || [])],
            meshCount: m.meshCount || 0,
            hasMixer: Boolean(m.mixer),
            playingClip: Boolean(m.activeAction?.isRunning?.()),
          }
        : null;
    },
    getInstancedMeshState: (objId) => {
      const obj = objectMap.get(objId);
      if (!obj || !obj.isInstancedMesh) return null;
      return {
        count: obj.count,
        hasColor: Boolean(obj.instanceColor),
        drawCalls: renderer?.info?.render?.calls ?? 0,
      };
    },
    getAnimationState: (animId) => {
      const a = animRuntimes.get(animId);
      return a
        ? { id: animId, playing: a.playing, time: a.time, duration: a.duration, loop: a.loop }
        : null;
    },
    projectPoint: (x, y, z) => {
      if (!camera || !THREE) return null;
      const v = new THREE.Vector3(Number(x), Number(y), Number(z)).project(camera);
      const rect = canvas.getBoundingClientRect();
      return {
        x: rect.left + (v.x * 0.5 + 0.5) * rect.width,
        y: rect.top + (-v.y * 0.5 + 0.5) * rect.height,
        ndc: [v.x, v.y, v.z],
      };
    },
    getGeometryRefCount: (geomId) => geometryRefs.get(geomId) || 0,
    hasGeometry: (geomId) => geometryMap.has(geomId),
    getMaterialRefCount: (matId) => materialRefs.get(matId) || 0,
    hasMaterial: (matId) => materialMap.has(matId),
    getTextureRefCount: (texId) => textureRefs.get(texId) || 0,
    hasTexture: (texId) => textureMap.has(texId),
  };

  const syncStats = () => {
    ctrlState.objectCount = objectMap.size;
    ctrlState.materials = materialMap.size;
    if (renderer) {
      ctrlState.drawCalls = renderer.info.render.calls;
      ctrlState.triangles = renderer.info.render.triangles;
      ctrlState.geometries = renderer.info.memory.geometries;
      ctrlState.textures = renderer.info.memory.textures;
    }
    if (camera && camera.isPerspectiveCamera) {
      ctrlState.aspect = camera.aspect;
    } else {
      ctrlState.aspect = ctrlState.width / Math.max(1, ctrlState.height);
    }
  };

  const renderNow = () => {
    if (!renderer || !scene || !camera || ctrlState.disposed || ctrlState.paused || ctrlState.contextLost) {
      return 0;
    }
    const r0 = performance.now();
    renderer.render(scene, camera);
    const dt = performance.now() - r0;
    ctrlState.demandRenders += 1;
    syncStats();
    if (!readyEmitted) {
      readyEmitted = true;
      ctrlState.firstRenderMs = dt;
      forwardEvent?.(viewId, { name: "ready", stats: { ...ctrlState } });
    }
    return dt;
  };

  const requestRender = () => {
    if (!renderer || ctrlState.disposed || ctrlState.paused || ctrlState.contextLost || document.hidden) {
      return;
    }
    if (!rafId && !loopId) {
      rafId = requestAnimationFrame(() => {
        rafId = 0;
        renderNow();
      });
    }
  };

  const easeValue = (mode, u) => {
    const t = Math.max(0, Math.min(1, u));
    if (mode === "step") return t < 1 ? 0 : 1;
    if (mode === "ease_in") return t * t;
    if (mode === "ease_out") return 1 - (1 - t) * (1 - t);
    if (mode === "ease_in_out") return t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;
    return t;
  };

  const sampleTrackValue = (track, t) => {
    const times = track.times;
    const vals = track.values;
    if (!times || times.length === 0) return null;
    if (times.length === 1 || t <= times[0]) return vals[0];
    const lastIdx = times.length - 1;
    if (t >= times[lastIdx]) return vals[lastIdx];

    let idx = 0;
    while (idx < lastIdx - 1 && t > times[idx + 1]) idx += 1;
    const t0 = times[idx];
    const t1 = times[idx + 1];
    const span = Math.max(1e-6, t1 - t0);
    const alpha = easeValue(track.interpolation, (t - t0) / span);
    if (track.interpolation === "step") return vals[idx];

    const v0 = vals[idx];
    const v1 = vals[idx + 1];
    if (track.prop === "quaternion" && Array.isArray(v0) && Array.isArray(v1)) {
      const q0 = new THREE.Quaternion(Number(v0[0]), Number(v0[1]), Number(v0[2]), Number(v0[3]));
      const q1 = new THREE.Quaternion(Number(v1[0]), Number(v1[1]), Number(v1[2]), Number(v1[3]));
      q0.slerp(q1, alpha);
      return [q0.x, q0.y, q0.z, q0.w];
    }
    if (track.prop === "color" && typeof v0 === "string" && typeof v1 === "string") {
      const c0 = new THREE.Color(v0);
      const c1 = new THREE.Color(v1);
      c0.lerp(c1, alpha);
      return `#${c0.getHexString()}`;
    }
    if (Array.isArray(v0) && Array.isArray(v1)) {
      return v0.map((n, k) => Number(n) + (Number(v1[k]) - Number(n)) * alpha);
    }
    return Number(v0) + (Number(v1) - Number(v0)) * alpha;
  };

  const applyTrackSample = (track, val) => {
    if (val == null) return;
    if (track.target_kind === "material") {
      const mat = materialMap.get(track.target_id);
      if (!mat) return;
      if (track.prop === "color" && mat.color) mat.color.set(String(val));
      else if (track.prop === "opacity") {
        mat.opacity = Number(val);
        mat.transparent = mat.transparent || mat.opacity < 1.0;
      } else if (track.prop === "emissive_intensity" && "emissiveIntensity" in mat) {
        mat.emissiveIntensity = Number(val);
      } else if (track.prop === "roughness" && "roughness" in mat) {
        mat.roughness = Number(val);
      } else if (track.prop === "metalness" && "metalness" in mat) {
        mat.metalness = Number(val);
      }
      mat.needsUpdate = true;
      return;
    }

    const obj = objectMap.get(track.target_id);
    if (!obj) return;
    if (track.prop === "position" && Array.isArray(val)) {
      obj.position.set(Number(val[0]), Number(val[1]), Number(val[2]));
    } else if (track.prop === "rotation" && Array.isArray(val)) {
      obj.rotation.set(Number(val[0]), Number(val[1]), Number(val[2]));
    } else if (track.prop === "quaternion" && Array.isArray(val)) {
      obj.quaternion.set(Number(val[0]), Number(val[1]), Number(val[2]), Number(val[3]));
    } else if (track.prop === "scale" && Array.isArray(val)) {
      obj.scale.set(Number(val[0]), Number(val[1]), Number(val[2]));
    } else if (track.prop === "color" && obj.color) {
      obj.color.set(String(val));
    } else if (track.prop === "intensity" && "intensity" in obj) {
      obj.intensity = Number(val);
    }
  };

  const applyAnimationAtTime = (rt, tSec) => {
    const dur = Math.max(1e-6, rt.duration);
    let sampleT = tSec;
    if (rt.loop === "pingpong") {
      const cycle = Math.floor(tSec / dur);
      const frac = tSec - cycle * dur;
      sampleT = cycle % 2 === 1 ? dur - frac : frac;
    } else {
      sampleT = tSec >= dur && rt.loop === "repeat" ? tSec % dur : Math.min(dur, tSec);
    }
    for (const track of rt.tracks) {
      applyTrackSample(track, sampleTrackValue(track, sampleT));
    }
  };

  const needsContinuousLoop = () => {
    if (ctrlState.disposed || ctrlState.paused || ctrlState.contextLost || document.hidden) return false;
    for (const rt of animRuntimes.values()) {
      if (rt.playing) return true;
    }
    for (const mr of modelRuntimes.values()) {
      if (mr.mixer && mr.activeAction?.isRunning?.()) return true;
    }
    if (orbitCtrl && orbitCtrl.enabled) {
      if (orbitCtrl.autoRotate) return true;
      if (orbitCtrl.enableDamping && (orbitDragging || orbitDampFrames > 0)) return true;
    }
    return false;
  };

  const ensureLoop = () => {
    if (loopId || !needsContinuousLoop()) return;
    lastLoopMs = performance.now();
    const tick = (now) => {
      loopId = 0;
      if (ctrlState.disposed || ctrlState.paused || ctrlState.contextLost || document.hidden) return;
      const dt = Math.min(0.1, Math.max(0, (now - lastLoopMs) / 1000));
      lastLoopMs = now;
      let dirty = false;

      if (orbitCtrl && orbitCtrl.enabled) {
        if (orbitCtrl.autoRotate || orbitDragging || orbitDampFrames > 0) {
          orbitCtrl.update();
          if (!orbitDragging && orbitDampFrames > 0) orbitDampFrames -= 1;
          dirty = true;
        }
      }

      for (const mr of modelRuntimes.values()) {
        if (mr.mixer && mr.activeAction?.isRunning?.()) {
          mr.mixer.update(dt);
          dirty = true;
        }
      }

      for (const rt of animRuntimes.values()) {
        if (!rt.playing) continue;
        dirty = true;
        rt.rawTime += dt * rt.speed;
        const dur = Math.max(1e-6, rt.duration);
        const curIter = Math.floor(rt.rawTime / dur);
        if (rt.loop === "once") {
          if (rt.rawTime >= dur) {
            rt.time = dur;
            applyAnimationAtTime(rt, dur);
            rt.playing = false;
            forwardEvent?.(viewId, { name: "animation_finished", anim_id: rt.id, clip: rt.name });
          } else {
            rt.time = rt.rawTime;
            applyAnimationAtTime(rt, rt.time);
          }
        } else {
          if (curIter > rt.iterCount) {
            rt.iterCount = curIter;
            if (rt.repetitions != null && rt.iterCount >= rt.repetitions) {
              rt.time = dur;
              applyAnimationAtTime(rt, dur);
              rt.playing = false;
              forwardEvent?.(viewId, {
                name: "animation_finished",
                anim_id: rt.id,
                clip: rt.name,
                iterations: rt.iterCount,
              });
              continue;
            }
            forwardEvent?.(viewId, {
              name: "animation_loop",
              anim_id: rt.id,
              clip: rt.name,
              iteration: rt.iterCount,
            });
          }
          rt.time = rt.rawTime % dur;
          applyAnimationAtTime(rt, rt.rawTime);
        }
      }

      if (dirty) renderNow();
      if (needsContinuousLoop()) {
        loopId = requestAnimationFrame(tick);
      }
    };
    loopId = requestAnimationFrame(tick);
  };

  const retainGeom = (geomId) => {
    if (!geomId) return;
    geometryRefs.set(geomId, (geometryRefs.get(geomId) || 0) + 1);
  };

  const releaseGeom = (geomId) => {
    if (!geomId) return;
    const next = (geometryRefs.get(geomId) || 0) - 1;
    if (next <= 0) {
      geometryRefs.delete(geomId);
      const geom = geometryMap.get(geomId);
      if (geom) {
        try { geom.dispose(); } catch {}
        geometryMap.delete(geomId);
      }
    } else {
      geometryRefs.set(geomId, next);
    }
  };

  const retainMat = (matId) => {
    if (!matId) return;
    materialRefs.set(matId, (materialRefs.get(matId) || 0) + 1);
  };

  const retainTex = (texId) => {
    if (!texId) return;
    textureRefs.set(texId, (textureRefs.get(texId) || 0) + 1);
  };

  const releaseTex = (texId) => {
    if (!texId) return;
    const next = (textureRefs.get(texId) || 0) - 1;
    if (next <= 0) {
      textureRefs.delete(texId);
      const tex = textureMap.get(texId);
      if (tex) {
        try { tex.dispose(); } catch {}
        textureMap.delete(texId);
      }
    } else {
      textureRefs.set(texId, next);
    }
  };

  const releaseMat = (matId) => {
    if (!matId) return;
    const next = (materialRefs.get(matId) || 0) - 1;
    if (next <= 0) {
      materialRefs.delete(matId);
      const mat = materialMap.get(matId);
      if (mat) {
        const texIds = mat.userData?.pfTexIds || {};
        for (const tid of Object.values(texIds)) {
          releaseTex(tid);
        }
        try { mat.dispose(); } catch {}
        materialMap.delete(matId);
      }
    } else {
      materialRefs.set(matId, next);
    }
  };

  const markMaterialsNeedUpdate = () => {
    for (const mat of materialMap.values()) {
      mat.needsUpdate = true;
    }
  };

  const resolveSide = (sideVal, doubleSided) => {
    if (doubleSided || sideVal === "double") return THREE.DoubleSide;
    if (sideVal === "back") return THREE.BackSide;
    return THREE.FrontSide;
  };

  const resolveWrap = (w) => {
    if (w === "repeat") return THREE.RepeatWrapping;
    if (w === "mirror") return THREE.MirroredRepeatWrapping;
    return THREE.ClampToEdgeWrapping;
  };

  const resolveMinFilter = (f) => {
    if (f === "nearest") return THREE.NearestFilter;
    if (f === "linear") return THREE.LinearFilter;
    return THREE.LinearMipmapLinearFilter;
  };

  const resolveMagFilter = (f) => (f === "nearest" ? THREE.NearestFilter : THREE.LinearFilter);

  const resolveColorSpace = (cs) => {
    if (cs === "srgb") return THREE.SRGBColorSpace;
    if (cs === "linear") return THREE.LinearSRGBColorSpace || THREE.NoColorSpace;
    return THREE.NoColorSpace;
  };

  const applyTextureParams = (tex, tSpec) => {
    if (!tex || !tSpec) return;
    tex.colorSpace = resolveColorSpace(tSpec.color_space || "srgb");
    tex.wrapS = resolveWrap(tSpec.wrap_s);
    tex.wrapT = resolveWrap(tSpec.wrap_t);
    tex.minFilter = resolveMinFilter(tSpec.min_filter);
    tex.magFilter = resolveMagFilter(tSpec.mag_filter);
    if (Array.isArray(tSpec.repeat) && tSpec.repeat.length >= 2) {
      tex.repeat.set(Number(tSpec.repeat[0]), Number(tSpec.repeat[1]));
    }
    if (Array.isArray(tSpec.offset) && tSpec.offset.length >= 2) {
      tex.offset.set(Number(tSpec.offset[0]), Number(tSpec.offset[1]));
    }
    if (tSpec.rotation !== undefined) tex.rotation = Number(tSpec.rotation);
    tex.flipY = Boolean(tSpec.flip_y);
    const maxAniso = renderer?.capabilities?.getMaxAnisotropy?.() || 1;
    tex.anisotropy = Math.max(1, Math.min(maxAniso, Number(tSpec.anisotropy ?? 1)));
    tex.userData.pfId = tSpec.id;
    tex.needsUpdate = true;
  };

  const buildTexture = (tSpec) => {
    if (!tSpec || !tSpec.id) return null;
    if (textureMap.has(tSpec.id)) {
      const existing = textureMap.get(tSpec.id);
      applyTextureParams(existing, tSpec);
      return existing;
    }
    let tex;
    if (tSpec.kind === "data") {
      const entry = pendingTextureBytes.get(tSpec.id);
      if (entry) {
        pendingTextureBytes.delete(tSpec.id);
        const w = Math.max(1, Number(entry.spec?.width ?? tSpec.width ?? 1));
        const h = Math.max(1, Number(entry.spec?.height ?? tSpec.height ?? 1));
        tex = new THREE.DataTexture(new Uint8Array(entry.buffer.slice(0)), w, h, THREE.RGBAFormat);
      } else {
        tex = new THREE.DataTexture(new Uint8Array([255, 255, 255, 255]), 1, 1, THREE.RGBAFormat);
      }
      tex.generateMipmaps = tSpec.min_filter === "mipmap_linear";
    } else {
      const src = String(tSpec.source || "").trim();
      if (!src || /^(?:https?:|javascript:|vbscript:)/i.test(src)) {
        return null;
      }
      tex = new THREE.TextureLoader().load(src, () => {
        requestRender();
      });
    }
    applyTextureParams(tex, tSpec);
    textureMap.set(tSpec.id, tex);
    return tex;
  };

  const applyBinaryToTexture = (tex, tSpec, arrayBuffer) => {
    if (!tex || !arrayBuffer) return;
    const w = Math.max(1, Number(tSpec?.width ?? tex.image?.width ?? 1));
    const h = Math.max(1, Number(tSpec?.height ?? tex.image?.height ?? 1));
    tex.image = { data: new Uint8Array(arrayBuffer.slice(0)), width: w, height: h };
    if (tSpec) applyTextureParams(tex, tSpec);
    else tex.needsUpdate = true;
  };

  const applyBinaryToGeometry = (geom, header, arrayBuffer) => {
    if (!geom || !header || !arrayBuffer) return;
    const attrs = header.attributes || {};
    for (const [attrName, info] of Object.entries(attrs)) {
      const offset = Number(info.offset || 0);
      const length = Number(info.length || 0);
      const itemSize = Number(info.item_size || 3);
      const norm = Boolean(info.normalized);
      let typed;
      if (info.dtype === "uint32") {
        typed = new Uint32Array(arrayBuffer, offset, length).slice();
      } else if (info.dtype === "uint16") {
        typed = new Uint16Array(arrayBuffer, offset, length).slice();
      } else {
        typed = new Float32Array(arrayBuffer, offset, length).slice();
      }
      geom.setAttribute(attrName, new THREE.BufferAttribute(typed, itemSize, norm));
    }
    if (header.index) {
      const iInfo = header.index;
      const offset = Number(iInfo.offset || 0);
      const length = Number(iInfo.length || 0);
      const idxArr =
        iInfo.dtype === "uint16"
          ? new Uint16Array(arrayBuffer, offset, length).slice()
          : new Uint32Array(arrayBuffer, offset, length).slice();
      geom.setIndex(new THREE.BufferAttribute(idxArr, 1));
    }
    if (attrs.position && !attrs.normal) {
      geom.computeVertexNormals();
    }
    geom.computeBoundingBox();
    geom.computeBoundingSphere();
  };

  const applyBinaryToInstances = (mesh, header, arrayBuffer) => {
    if (!mesh || !mesh.isInstancedMesh || !header || !arrayBuffer) return;
    const count = Math.min(mesh.count, Number(header.count ?? mesh.count));
    const matFloatCount = count * 16;
    const matSrc = new Float32Array(arrayBuffer, 0, matFloatCount);
    mesh.instanceMatrix.array.set(matSrc);
    mesh.instanceMatrix.needsUpdate = true;

    if (header.has_colors) {
      const colorOffsetBytes = matFloatCount * 4;
      const rgbSrc = new Float32Array(arrayBuffer, colorOffsetBytes, count * 3).slice();
      mesh.instanceColor = new THREE.InstancedBufferAttribute(rgbSrc, 3);
      mesh.instanceColor.needsUpdate = true;
    }
    mesh.computeBoundingBox();
    mesh.computeBoundingSphere();
  };

  const buildGeometry = (gSpec) => {
    if (!gSpec) return new THREE.BoxGeometry(1, 1, 1);
    if (gSpec.id && geometryMap.has(gSpec.id)) {
      return geometryMap.get(gSpec.id);
    }
    let geom;
    switch (gSpec.kind) {
      case "box":
        geom = new THREE.BoxGeometry(
          Number(gSpec.width ?? 1),
          Number(gSpec.height ?? 1),
          Number(gSpec.depth ?? 1),
          Number(gSpec.width_segments ?? 1),
          Number(gSpec.height_segments ?? 1),
          Number(gSpec.depth_segments ?? 1),
        );
        break;
      case "sphere":
        geom = new THREE.SphereGeometry(
          Number(gSpec.radius ?? 0.5),
          Number(gSpec.width_segments ?? 24),
          Number(gSpec.height_segments ?? 16),
          Number(gSpec.phi_start ?? 0),
          Number(gSpec.phi_length ?? Math.PI * 2),
          Number(gSpec.theta_start ?? 0),
          Number(gSpec.theta_length ?? Math.PI),
        );
        break;
      case "plane":
        geom = new THREE.PlaneGeometry(
          Number(gSpec.width ?? 1),
          Number(gSpec.height ?? 1),
          Number(gSpec.width_segments ?? 1),
          Number(gSpec.height_segments ?? 1),
        );
        break;
      case "cylinder":
        geom = new THREE.CylinderGeometry(
          Number(gSpec.radius_top ?? 0.5),
          Number(gSpec.radius_bottom ?? 0.5),
          Number(gSpec.height ?? 1),
          Number(gSpec.radial_segments ?? 24),
          Number(gSpec.height_segments ?? 1),
          Boolean(gSpec.open_ended),
        );
        break;
      case "cone":
        geom = new THREE.ConeGeometry(
          Number(gSpec.radius ?? 0.5),
          Number(gSpec.height ?? 1),
          Number(gSpec.radial_segments ?? 24),
          Number(gSpec.height_segments ?? 1),
          Boolean(gSpec.open_ended),
        );
        break;
      case "torus":
        geom = new THREE.TorusGeometry(
          Number(gSpec.radius ?? 0.5),
          Number(gSpec.tube ?? 0.2),
          Number(gSpec.radial_segments ?? 16),
          Number(gSpec.tubular_segments ?? 32),
          Number(gSpec.arc ?? Math.PI * 2),
        );
        break;
      case "capsule":
        geom = new THREE.CapsuleGeometry(
          Number(gSpec.radius ?? 0.35),
          Number(gSpec.length ?? 0.8),
          Number(gSpec.cap_segments ?? 8),
          Number(gSpec.radial_segments ?? 16),
        );
        break;
      case "buffer":
        geom = new THREE.BufferGeometry();
        if (gSpec.id && pendingBinary.has(gSpec.id)) {
          const entry = pendingBinary.get(gSpec.id);
          pendingBinary.delete(gSpec.id);
          applyBinaryToGeometry(geom, entry.header, entry.buffer);
        }
        break;
      default:
        geom = new THREE.BoxGeometry(1, 1, 1);
        break;
    }
    if (gSpec.id) {
      geom.userData.pfId = gSpec.id;
      geometryMap.set(gSpec.id, geom);
    }
    return geom;
  };

  const TEX_SLOT_MAP = {
    map: "map",
    normal_map: "normalMap",
    roughness_map: "roughnessMap",
    metalness_map: "metalnessMap",
    alpha_map: "alphaMap",
    emissive_map: "emissiveMap",
  };

  const buildMaterial = (mSpec) => {
    if (!mSpec) return new THREE.MeshStandardMaterial({ color: 0x7c5cfc });
    if (mSpec.id && materialMap.has(mSpec.id)) {
      return materialMap.get(mSpec.id);
    }
    const opacity = Number(mSpec.opacity ?? 1.0);
    const transparent = Boolean(mSpec.transparent || opacity < 1.0);
    const baseOpts = {
      opacity,
      transparent,
      alphaTest: Number(mSpec.alpha_test ?? 0.0),
      depthWrite: mSpec.depth_write !== false,
      depthTest: mSpec.depth_test !== false,
      side: resolveSide(mSpec.side, mSpec.double_sided),
      wireframe: Boolean(mSpec.wireframe),
      visible: mSpec.visible !== false,
    };
    const colorOpts = {
      ...baseOpts,
      color: new THREE.Color(String(mSpec.color || "#ffffff")),
    };

    let mat;
    if (mSpec.kind === "basic") {
      mat = new THREE.MeshBasicMaterial(colorOpts);
    } else if (mSpec.kind === "phong") {
      mat = new THREE.MeshPhongMaterial({
        ...colorOpts,
        specular: new THREE.Color(String(mSpec.specular || "#222222")),
        shininess: Number(mSpec.shininess ?? 30.0),
        emissive: new THREE.Color(String(mSpec.emissive || "#000000")),
        emissiveIntensity: Number(mSpec.emissive_intensity ?? 1.0),
        flatShading: Boolean(mSpec.flat_shading),
      });
    } else if (mSpec.kind === "normal") {
      mat = new THREE.MeshNormalMaterial({
        ...baseOpts,
        flatShading: Boolean(mSpec.flat_shading),
      });
    } else if (mSpec.kind === "line_basic") {
      mat = new THREE.LineBasicMaterial({
        color: colorOpts.color,
        opacity,
        transparent,
        depthWrite: baseOpts.depthWrite,
        depthTest: baseOpts.depthTest,
        linewidth: Number(mSpec.linewidth ?? 1.0),
      });
      mat.visible = baseOpts.visible;
    } else if (mSpec.kind === "points") {
      mat = new THREE.PointsMaterial({
        color: colorOpts.color,
        size: Number(mSpec.size ?? 0.08),
        sizeAttenuation: mSpec.size_attenuation !== false,
        opacity,
        transparent,
        alphaTest: baseOpts.alphaTest,
        depthWrite: baseOpts.depthWrite,
        depthTest: baseOpts.depthTest,
      });
      mat.visible = baseOpts.visible;
    } else {
      mat = new THREE.MeshStandardMaterial({
        ...colorOpts,
        roughness: Number(mSpec.roughness ?? 0.55),
        metalness: Number(mSpec.metalness ?? 0.15),
        emissive: new THREE.Color(String(mSpec.emissive || "#000000")),
        emissiveIntensity: Number(mSpec.emissive_intensity ?? 1.0),
        flatShading: Boolean(mSpec.flat_shading),
      });
    }

    mat.userData.pfTexIds = {};
    const texSpecs = mSpec.textures || {};
    for (const [slot, tSpec] of Object.entries(texSpecs)) {
      const threeSlot = TEX_SLOT_MAP[slot];
      if (!threeSlot || !(threeSlot in mat) || !tSpec) continue;
      const texObj = buildTexture(tSpec);
      if (texObj) {
        retainTex(tSpec.id);
        mat[threeSlot] = texObj;
        mat.userData.pfTexIds[slot] = tSpec.id;
      }
    }

    if (mSpec.id) {
      mat.userData.pfId = mSpec.id;
      materialMap.set(mSpec.id, mat);
    }
    return mat;
  };

  const applyShadowConfig = (light, sSpec) => {
    if (!light || !("shadow" in light) || !light.shadow || !sSpec) return;
    light.castShadow = Boolean(sSpec.enabled);
    if (Array.isArray(sSpec.map_size) && sSpec.map_size.length >= 2) {
      const nw = Math.max(64, Number(sSpec.map_size[0]));
      const nh = Math.max(64, Number(sSpec.map_size[1]));
      if (light.shadow.mapSize.x !== nw || light.shadow.mapSize.y !== nh) {
        light.shadow.mapSize.set(nw, nh);
        if (light.shadow.map) {
          try { light.shadow.map.dispose(); } catch {}
          light.shadow.map = null;
        }
      }
    }
    if (sSpec.bias !== undefined) light.shadow.bias = Number(sSpec.bias);
    if (sSpec.normal_bias !== undefined) light.shadow.normalBias = Number(sSpec.normal_bias);
    if (sSpec.radius !== undefined) light.shadow.radius = Number(sSpec.radius);
    if (
      Array.isArray(sSpec.camera_bounds) &&
      sSpec.camera_bounds.length >= 6 &&
      light.shadow.camera?.isOrthographicCamera
    ) {
      const cam = light.shadow.camera;
      cam.left = Number(sSpec.camera_bounds[0]);
      cam.right = Number(sSpec.camera_bounds[1]);
      cam.top = Number(sSpec.camera_bounds[2]);
      cam.bottom = Number(sSpec.camera_bounds[3]);
      cam.near = Number(sSpec.camera_bounds[4]);
      cam.far = Number(sSpec.camera_bounds[5]);
      cam.updateProjectionMatrix();
    }
  };

  const applyObjectTransform = (obj3, oSpec) => {
    if (Array.isArray(oSpec.position)) {
      obj3.position.set(Number(oSpec.position[0]), Number(oSpec.position[1]), Number(oSpec.position[2]));
    }
    if (Array.isArray(oSpec.quaternion)) {
      obj3.quaternion.set(
        Number(oSpec.quaternion[0]),
        Number(oSpec.quaternion[1]),
        Number(oSpec.quaternion[2]),
        Number(oSpec.quaternion[3]),
      );
    } else if (Array.isArray(oSpec.rotation)) {
      obj3.rotation.set(Number(oSpec.rotation[0]), Number(oSpec.rotation[1]), Number(oSpec.rotation[2]));
    }
    if (Array.isArray(oSpec.scale)) {
      obj3.scale.set(Number(oSpec.scale[0]), Number(oSpec.scale[1]), Number(oSpec.scale[2]));
    }
    if (oSpec.visible !== undefined) obj3.visible = Boolean(oSpec.visible);
    if (oSpec.cast_shadow !== undefined && !obj3.isLight) obj3.castShadow = Boolean(oSpec.cast_shadow);
    if (oSpec.receive_shadow !== undefined) obj3.receiveShadow = Boolean(oSpec.receive_shadow);
    if (oSpec.pickable !== undefined) obj3.userData.pfPickable = Boolean(oSpec.pickable);
    if (oSpec.render_order !== undefined) obj3.renderOrder = Number(oSpec.render_order);
  };

  const startModelClip = (objId, clipRef, loop, speed) => {
    const rt = modelRuntimes.get(objId);
    if (!rt || !rt.mixer || !rt.clips || rt.clips.length === 0) return false;
    let targetClip = null;
    if (typeof clipRef === "number") {
      targetClip = rt.clips[clipRef] || null;
    } else {
      targetClip = rt.clips.find((c) => c.name === String(clipRef)) || rt.clips[0] || null;
    }
    if (!targetClip) return false;
    if (rt.activeAction) {
      rt.activeAction.stop();
    }
    const action = rt.mixer.clipAction(targetClip);
    action.setLoop(loop ? THREE.LoopRepeat : THREE.LoopOnce, Infinity);
    action.clampWhenFinished = !loop;
    action.timeScale = Number(speed ?? 1.0);
    action.reset().play();
    rt.activeAction = action;
    ensureLoop();
    return true;
  };

  const finalizeLoadedGltf = (obj3, oSpec, gltf) => {
    if (ctrlState.disposed || !objectMap.has(oSpec.id)) return;
    const gRoot = gltf.scene || gltf.scenes?.[0];
    if (!gRoot) {
      modelRuntimes.set(oSpec.id, { status: "error", error: "GLTF contained no scene", animations: [] });
      forwardEvent?.(viewId, { name: "model_error", object_id: oSpec.id, message: "Empty GLTF scene" });
      return;
    }
    const meshNames = [];
    const nodeNames = [];
    const gltfResources = { geometries: [], materials: [], textures: [] };
    gRoot.traverse((child) => {
      if (child.name) nodeNames.push(child.name);
      child.userData.pfRootOwnerId = oSpec.id;
      child.userData.pfPickable = oSpec.pickable !== false;
      if (child.isMesh) {
        meshNames.push(child.name || child.type);
        child.castShadow = Boolean(oSpec.cast_shadow);
        child.receiveShadow = Boolean(oSpec.receive_shadow);
        if (child.geometry) gltfResources.geometries.push(child.geometry);
        const mats = Array.isArray(child.material) ? child.material : [child.material];
        for (const m of mats) {
          if (!m) continue;
          gltfResources.materials.push(m);
          for (const key of ["map", "normalMap", "roughnessMap", "metalnessMap", "emissiveMap", "aoMap"]) {
            if (m[key]) gltfResources.textures.push(m[key]);
          }
        }
      }
    });
    obj3.add(gRoot);
    const clips = gltf.animations || [];
    const mixer = clips.length > 0 ? new THREE.AnimationMixer(gRoot) : null;
    const rt = {
      status: "loaded",
      error: null,
      mixer,
      clips,
      activeAction: null,
      animations: clips.map((c) => c.name || "Clip"),
      meshCount: meshNames.length,
      resources: gltfResources,
    };
    modelRuntimes.set(oSpec.id, rt);
    if (oSpec.active_clip != null && mixer) {
      startModelClip(oSpec.id, oSpec.active_clip, oSpec.clip_loop !== false, oSpec.clip_speed ?? 1.0);
    }
    forwardEvent?.(viewId, {
      name: "model_loaded",
      object_id: oSpec.id,
      animations: rt.animations,
      mesh_count: meshNames.length,
      node_names: nodeNames,
    });
    requestRender();
  };

  const loadGltfIntoGroup = (obj3, oSpec) => {
    const rtInit = { status: "loading", error: null, animations: [], meshCount: 0 };
    modelRuntimes.set(oSpec.id, rtInit);
    void loadGLTFLoader()
      .then(({ GLTFLoader }) => {
        if (ctrlState.disposed || !objectMap.has(oSpec.id)) return;
        const loader = new GLTFLoader();
        if (pendingGltf.has(oSpec.id)) {
          const buf = pendingGltf.get(oSpec.id);
          pendingGltf.delete(oSpec.id);
          loader.parse(
            buf,
            "",
            (gltf) => finalizeLoadedGltf(obj3, oSpec, gltf),
            (err) => {
              const msg = err instanceof Error ? err.message : String(err);
              modelRuntimes.set(oSpec.id, { status: "error", error: msg, animations: [] });
              forwardEvent?.(viewId, { name: "model_error", object_id: oSpec.id, message: msg });
            },
          );
          return;
        }
        if (oSpec.has_binary) {
          pendingGltfWaiters.set(oSpec.id, (buf) => {
            if (ctrlState.disposed || !objectMap.has(oSpec.id)) return;
            loader.parse(
              buf,
              "",
              (gltf) => finalizeLoadedGltf(obj3, oSpec, gltf),
              (err) => {
                const msg = err instanceof Error ? err.message : String(err);
                modelRuntimes.set(oSpec.id, { status: "error", error: msg, animations: [] });
                forwardEvent?.(viewId, { name: "model_error", object_id: oSpec.id, message: msg });
              },
            );
          });
          return;
        }
        const src = String(oSpec.source || "").trim();
        if (!src || /^(?:https?:|javascript:|vbscript:)/i.test(src)) {
          const msg = `Blocked external GLTF source: ${src}`;
          modelRuntimes.set(oSpec.id, { status: "error", error: msg, animations: [] });
          forwardEvent?.(viewId, { name: "model_error", object_id: oSpec.id, message: msg });
          return;
        }
        loader.load(
          src,
          (gltf) => finalizeLoadedGltf(obj3, oSpec, gltf),
          undefined,
          (err) => {
            const msg = err instanceof Error ? err.message : String(err);
            modelRuntimes.set(oSpec.id, { status: "error", error: msg, animations: [] });
            forwardEvent?.(viewId, { name: "model_error", object_id: oSpec.id, message: msg });
          },
        );
      })
      .catch((err) => {
        const msg = err instanceof Error ? err.message : String(err);
        modelRuntimes.set(oSpec.id, { status: "error", error: msg, animations: [] });
        forwardEvent?.(viewId, { name: "model_error", object_id: oSpec.id, message: msg });
      });
  };

  const buildObject = (oSpec) => {
    let obj3;
    if (oSpec.kind === "mesh") {
      const geom = buildGeometry(oSpec.geometry);
      const mat = buildMaterial(oSpec.material);
      retainGeom(oSpec.geometry?.id);
      retainMat(oSpec.material?.id);
      obj3 = new THREE.Mesh(geom, mat);
    } else if (oSpec.kind === "instanced_mesh") {
      const geom = buildGeometry(oSpec.geometry);
      const mat = buildMaterial(oSpec.material);
      retainGeom(oSpec.geometry?.id);
      retainMat(oSpec.material?.id);
      const cnt = Math.max(1, Number(oSpec.count ?? 1));
      obj3 = new THREE.InstancedMesh(geom, mat, cnt);
      obj3.frustumCulled = oSpec.frustum_culled !== false;
      if (oSpec.id && pendingInstances.has(oSpec.id)) {
        const entry = pendingInstances.get(oSpec.id);
        pendingInstances.delete(oSpec.id);
        applyBinaryToInstances(obj3, entry.header, entry.buffer);
      }
    } else if (oSpec.kind === "gltf_model") {
      obj3 = new THREE.Group();
    } else if (oSpec.kind === "line") {
      const geom = buildGeometry(oSpec.geometry);
      const mat = buildMaterial(oSpec.material);
      retainGeom(oSpec.geometry?.id);
      retainMat(oSpec.material?.id);
      obj3 = new THREE.Line(geom, mat);
    } else if (oSpec.kind === "points") {
      const geom = buildGeometry(oSpec.geometry);
      const mat = buildMaterial(oSpec.material);
      retainGeom(oSpec.geometry?.id);
      retainMat(oSpec.material?.id);
      obj3 = new THREE.Points(geom, mat);
    } else if (oSpec.kind === "axes_helper") {
      obj3 = new THREE.AxesHelper(Number(oSpec.size ?? 1.0));
    } else if (oSpec.kind === "grid_helper") {
      obj3 = new THREE.GridHelper(
        Number(oSpec.size ?? 10.0),
        Number(oSpec.divisions ?? 10),
        String(oSpec.color_center || "#64748b"),
        String(oSpec.color_grid || "#334155"),
      );
    } else if (oSpec.kind === "ambient_light") {
      obj3 = new THREE.AmbientLight(String(oSpec.color || "#ffffff"), Number(oSpec.intensity ?? 0.6));
    } else if (oSpec.kind === "hemisphere_light") {
      obj3 = new THREE.HemisphereLight(
        String(oSpec.color || "#dbeafe"),
        String(oSpec.ground_color || "#1e293b"),
        Number(oSpec.intensity ?? 0.6),
      );
    } else if (oSpec.kind === "directional_light") {
      obj3 = new THREE.DirectionalLight(String(oSpec.color || "#ffffff"), Number(oSpec.intensity ?? 1.2));
      if (Array.isArray(oSpec.target)) {
        obj3.target.position.set(Number(oSpec.target[0]), Number(oSpec.target[1]), Number(oSpec.target[2]));
      }
      if (scene) scene.add(obj3.target);
      applyShadowConfig(obj3, oSpec.shadow);
    } else if (oSpec.kind === "point_light") {
      obj3 = new THREE.PointLight(
        String(oSpec.color || "#ffffff"),
        Number(oSpec.intensity ?? 15.0),
        Number(oSpec.distance ?? 0.0),
        Number(oSpec.decay ?? 2.0),
      );
      applyShadowConfig(obj3, oSpec.shadow);
    } else if (oSpec.kind === "spot_light") {
      obj3 = new THREE.SpotLight(
        String(oSpec.color || "#ffffff"),
        Number(oSpec.intensity ?? 25.0),
        Number(oSpec.distance ?? 0.0),
        Number(oSpec.angle ?? Math.PI / 6),
        Number(oSpec.penumbra ?? 0.25),
        Number(oSpec.decay ?? 2.0),
      );
      if (Array.isArray(oSpec.target)) {
        obj3.target.position.set(Number(oSpec.target[0]), Number(oSpec.target[1]), Number(oSpec.target[2]));
      }
      if (scene) scene.add(obj3.target);
      applyShadowConfig(obj3, oSpec.shadow);
    } else if (oSpec.kind === "group") {
      obj3 = new THREE.Group();
    } else {
      obj3 = new THREE.Object3D();
    }
    obj3.name = String(oSpec.name || "");
    obj3.userData.pfId = oSpec.id;
    applyObjectTransform(obj3, oSpec);
    if (oSpec.id) objectMap.set(oSpec.id, obj3);
    if (oSpec.kind === "gltf_model") {
      loadGltfIntoGroup(obj3, oSpec);
    }
    if (oSpec.interactive) ensurePointerListeners();
    for (const ch of oSpec.children || []) {
      obj3.add(buildObject(ch));
    }
    return obj3;
  };

  const unregisterAndReleaseSubtree = (obj3) => {
    if (!obj3) return;
    const pid = obj3.userData?.pfId;
    if (pid) {
      objectMap.delete(pid);
      if (transformCtrl && transformCtrl.object === obj3) {
        transformCtrl.detach();
      }
      const mr = modelRuntimes.get(pid);
      if (mr) {
        if (mr.mixer) mr.mixer.stopAllAction();
        for (const g of mr.resources?.geometries || []) {
          try { g.dispose(); } catch {}
        }
        for (const m of mr.resources?.materials || []) {
          try { m.dispose(); } catch {}
        }
        for (const t of mr.resources?.textures || []) {
          try { t.dispose(); } catch {}
        }
        modelRuntimes.delete(pid);
      }
    }
    if (obj3.target && obj3.target.parent) {
      obj3.target.parent.remove(obj3.target);
    }
    if (obj3.shadow?.map) {
      try { obj3.shadow.map.dispose(); } catch {}
      obj3.shadow.map = null;
    }
    if (obj3.geometry?.userData?.pfId) releaseGeom(obj3.geometry.userData.pfId);
    if (obj3.material?.userData?.pfId) releaseMat(obj3.material.userData.pfId);
    for (const ch of obj3.children || []) {
      unregisterAndReleaseSubtree(ch);
    }
  };

  const applyFogSpec = (fogSpec) => {
    if (!scene || !THREE) return;
    const hadFog = Boolean(scene.fog);
    if (!fogSpec) {
      scene.fog = null;
    } else if (fogSpec.kind === "exp2") {
      scene.fog = new THREE.FogExp2(String(fogSpec.color || "#0f172a"), Number(fogSpec.density ?? 0.04));
    } else {
      scene.fog = new THREE.Fog(
        String(fogSpec.color || "#0f172a"),
        Number(fogSpec.near ?? 6.0),
        Number(fogSpec.far ?? 28.0),
      );
    }
    if (hadFog !== Boolean(scene.fog)) {
      markMaterialsNeedUpdate();
    }
  };

  const applySceneEnvSpec = (envSpec) => {
    if (!scene) return;
    const oldId = sceneEnvTexId;
    if (!envSpec) {
      sceneEnvTexId = null;
      scene.environment = null;
    } else {
      const texObj = buildTexture(envSpec);
      if (texObj) {
        retainTex(envSpec.id);
        sceneEnvTexId = envSpec.id;
        scene.environment = texObj;
      }
    }
    if (oldId && oldId !== sceneEnvTexId) releaseTex(oldId);
    markMaterialsNeedUpdate();
  };

  const resolveToneMapping = (name) => {
    switch (name) {
      case "none": return THREE.NoToneMapping;
      case "linear": return THREE.LinearToneMapping;
      case "reinhard": return THREE.ReinhardToneMapping;
      case "cineon": return THREE.CineonToneMapping;
      case "neutral": return THREE.NeutralToneMapping ?? THREE.ACESFilmicToneMapping;
      default: return THREE.ACESFilmicToneMapping;
    }
  };

  const resolveShadowType = (name) => {
    switch (name) {
      case "basic": return THREE.BasicShadowMap;
      case "pcf": return THREE.PCFShadowMap;
      default: return THREE.PCFSoftShadowMap;
    }
  };

  const buildCameraFromSpec = (cSpec, aspect) => {
    const pos = cSpec.position || [4, 3, 5];
    const tgt = cSpec.target || [0, 0, 0];
    const up = cSpec.up || [0, 1, 0];
    let cam;
    if (cSpec.kind === "orthographic") {
      const fh = Number(cSpec.frustum_height ?? 8.0);
      const halfH = fh * 0.5;
      const autoAspect = cSpec.auto_aspect !== false;
      const left = autoAspect ? -halfH * aspect : Number(cSpec.left ?? -halfH * aspect);
      const right = autoAspect ? halfH * aspect : Number(cSpec.right ?? halfH * aspect);
      const top = autoAspect ? halfH : Number(cSpec.top ?? halfH);
      const bottom = autoAspect ? -halfH : Number(cSpec.bottom ?? -halfH);
      cam = new THREE.OrthographicCamera(
        left,
        right,
        top,
        bottom,
        Number(cSpec.near ?? 0.1),
        Number(cSpec.far ?? 1000),
      );
      cam.userData.pfAutoAspect = autoAspect;
      cam.userData.pfFrustumHeight = fh;
    } else {
      cam = new THREE.PerspectiveCamera(
        Number(cSpec.fov ?? 45),
        aspect,
        Number(cSpec.near ?? 0.1),
        Number(cSpec.far ?? 1000),
      );
    }
    cam.zoom = Number(cSpec.zoom ?? 1.0);
    cam.up.set(Number(up[0]), Number(up[1]), Number(up[2]));
    cam.position.set(Number(pos[0]), Number(pos[1]), Number(pos[2]));
    cam.userData.pfTarget = [Number(tgt[0]), Number(tgt[1]), Number(tgt[2])];
    cam.lookAt(...cam.userData.pfTarget);
    cam.updateProjectionMatrix();
    return cam;
  };

  const applyOrbitProps = (ctrl, oSpec) => {
    if (!ctrl || !oSpec) return;
    if (oSpec.enabled !== undefined) ctrl.enabled = Boolean(oSpec.enabled);
    if (oSpec.enable_rotate !== undefined) ctrl.enableRotate = Boolean(oSpec.enable_rotate);
    if (oSpec.enable_zoom !== undefined) ctrl.enableZoom = Boolean(oSpec.enable_zoom);
    if (oSpec.enable_pan !== undefined) ctrl.enablePan = Boolean(oSpec.enable_pan);
    if (oSpec.enable_damping !== undefined) ctrl.enableDamping = Boolean(oSpec.enable_damping);
    if (oSpec.damping_factor !== undefined) ctrl.dampingFactor = Number(oSpec.damping_factor);
    if (oSpec.auto_rotate !== undefined) ctrl.autoRotate = Boolean(oSpec.auto_rotate);
    if (oSpec.auto_rotate_speed !== undefined) ctrl.autoRotateSpeed = Number(oSpec.auto_rotate_speed);
    if (oSpec.min_distance !== undefined) ctrl.minDistance = Number(oSpec.min_distance);
    if (oSpec.max_distance !== undefined) ctrl.maxDistance = Number(oSpec.max_distance);
    if (oSpec.min_polar_angle !== undefined) ctrl.minPolarAngle = Number(oSpec.min_polar_angle);
    if (oSpec.max_polar_angle !== undefined) ctrl.maxPolarAngle = Number(oSpec.max_polar_angle);
    if (oSpec.min_azimuth_angle !== undefined) ctrl.minAzimuthAngle = Number(oSpec.min_azimuth_angle);
    if (oSpec.max_azimuth_angle !== undefined) ctrl.maxAzimuthAngle = Number(oSpec.max_azimuth_angle);
    if (oSpec.rotate_speed !== undefined) ctrl.rotateSpeed = Number(oSpec.rotate_speed);
    if (oSpec.zoom_speed !== undefined) ctrl.zoomSpeed = Number(oSpec.zoom_speed);
    if (oSpec.pan_speed !== undefined) ctrl.panSpeed = Number(oSpec.pan_speed);
    if (oSpec.screen_space_panning !== undefined) ctrl.screenSpacePanning = Boolean(oSpec.screen_space_panning);
    if (Array.isArray(oSpec.target)) {
      ctrl.target.set(Number(oSpec.target[0]), Number(oSpec.target[1]), Number(oSpec.target[2]));
    }
    ctrl.update();
    if (ctrl.autoRotate) ensureLoop();
  };

  const emitOrbitEvent = (name) => {
    if (!orbitCtrl || !camera) return;
    forwardEvent?.(viewId, {
      name,
      camera_position: [camera.position.x, camera.position.y, camera.position.z],
      target: [orbitCtrl.target.x, orbitCtrl.target.y, orbitCtrl.target.z],
      zoom: camera.zoom,
    });
  };

  const setupOrbitControls = (oSpec) => {
    orbitSpec = oSpec || null;
    if (orbitCtrl) {
      try { orbitCtrl.dispose(); } catch {}
      orbitCtrl = null;
    }
    if (!oSpec || !camera || ctrlState.disposed) return;
    void loadOrbitControls().then(({ OrbitControls }) => {
      if (ctrlState.disposed || orbitSpec !== oSpec || !camera) return;
      orbitCtrl = new OrbitControls(camera, canvas);
      const tgt = oSpec.target || camera.userData?.pfTarget || [0, 0, 0];
      orbitCtrl.target.set(Number(tgt[0]), Number(tgt[1]), Number(tgt[2]));
      applyOrbitProps(orbitCtrl, oSpec);

      const throttle = Number(oSpec.sync_throttle_ms ?? 80);
      orbitCtrl.addEventListener("start", () => {
        orbitDragging = true;
        orbitDampFrames = 45;
        emitOrbitEvent("controls_start");
        ensureLoop();
      });
      orbitCtrl.addEventListener("change", () => {
        const now = performance.now();
        if (now - lastOrbitSyncMs >= throttle) {
          lastOrbitSyncMs = now;
          emitOrbitEvent("controls_change");
        }
        requestRender();
      });
      orbitCtrl.addEventListener("end", () => {
        orbitDragging = false;
        emitOrbitEvent("controls_end");
        if (orbitCtrl?.enableDamping) {
          orbitDampFrames = 45;
          ensureLoop();
        }
      });
      requestRender();
    });
  };

  const applyTransformProps = (ctrl, tSpec) => {
    if (!ctrl || !tSpec) return;
    if (tSpec.mode !== undefined) ctrl.setMode(String(tSpec.mode));
    if (tSpec.space !== undefined) ctrl.setSpace(String(tSpec.space));
    if (tSpec.size !== undefined) ctrl.setSize(Number(tSpec.size));
    if (tSpec.enabled !== undefined) ctrl.enabled = Boolean(tSpec.enabled);
    if ("translation_snap" in tSpec) ctrl.setTranslationSnap(tSpec.translation_snap ?? null);
    if ("rotation_snap" in tSpec) ctrl.setRotationSnap(tSpec.rotation_snap ?? null);
    if ("scale_snap" in tSpec) ctrl.setScaleSnap(tSpec.scale_snap ?? null);
    if (tSpec.show_x !== undefined) ctrl.showX = Boolean(tSpec.show_x);
    if (tSpec.show_y !== undefined) ctrl.showY = Boolean(tSpec.show_y);
    if (tSpec.show_z !== undefined) ctrl.showZ = Boolean(tSpec.show_z);
    if ("object_id" in tSpec) {
      const target = tSpec.object_id ? objectMap.get(tSpec.object_id) : null;
      if (target) ctrl.attach(target);
      else ctrl.detach();
    }
  };

  const setupTransformControls = (tSpec) => {
    transformSpec = tSpec || null;
    if (transformCtrl) {
      const helper = transformCtrl.getHelper?.();
      if (helper && helper.parent) helper.parent.remove(helper);
      try { transformCtrl.dispose(); } catch {}
      transformCtrl = null;
    }
    if (!tSpec || !camera || !scene || ctrlState.disposed) return;
    void loadTransformControls().then(({ TransformControls }) => {
      if (ctrlState.disposed || transformSpec !== tSpec || !camera || !scene) return;
      transformCtrl = new TransformControls(camera, canvas);
      const helper = transformCtrl.getHelper();
      helper.userData.pfIgnorePick = true;
      scene.add(helper);
      applyTransformProps(transformCtrl, tSpec);

      transformCtrl.addEventListener("dragging-changed", (ev) => {
        if (orbitCtrl) {
          orbitCtrl.enabled = !ev.value && (orbitSpec?.enabled !== false);
        }
        const attached = transformCtrl.object;
        forwardEvent?.(viewId, {
          name: "transform_dragging",
          dragging: Boolean(ev.value),
          object_id: attached?.userData?.pfId ?? null,
        });
      });
      transformCtrl.addEventListener("objectChange", () => {
        const obj = transformCtrl.object;
        if (obj?.userData?.pfId) {
          forwardEvent?.(viewId, {
            name: "transform_object_change",
            object_id: obj.userData.pfId,
            position: [obj.position.x, obj.position.y, obj.position.z],
            rotation: [obj.rotation.x, obj.rotation.y, obj.rotation.z],
            scale: [obj.scale.x, obj.scale.y, obj.scale.z],
          });
        }
        requestRender();
      });
      requestRender();
    });
  };

  const isIgnoredGizmo = (obj) => {
    let cur = obj;
    while (cur) {
      if (
        cur.userData?.pfIgnorePick ||
        cur.isTransformControls ||
        cur.isTransformControlsGizmo ||
        cur.isTransformControlsPlane
      ) {
        return true;
      }
      cur = cur.parent;
    }
    return false;
  };

  const findPickOwnerId = (obj) => {
    let cur = obj;
    while (cur) {
      if (cur.userData?.pfPickable === false) return null;
      if (cur.userData?.pfRootOwnerId) return cur.userData.pfRootOwnerId;
      if (cur.userData?.pfId) return cur.userData.pfId;
      cur = cur.parent;
    }
    return null;
  };

  const pickAtClient = (clientX, clientY) => {
    if (!renderer || !scene || !camera || !THREE) return null;
    const rect = canvas.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return null;
    const ndcX = ((clientX - rect.left) / rect.width) * 2 - 1;
    const ndcY = -((clientY - rect.top) / rect.height) * 2 + 1;
    const raycaster = new THREE.Raycaster();
    raycaster.params.Line.threshold = 0.08;
    raycaster.params.Points.threshold = 0.1;
    raycaster.setFromCamera(new THREE.Vector2(ndcX, ndcY), camera);
    const hits = raycaster.intersectObjects(scene.children, true);
    for (const h of hits) {
      if (isIgnoredGizmo(h.object)) continue;
      if ((h.object.isGridHelper || h.object.isAxesHelper || h.object.isLight) && h.object.userData?.pfPickable !== true) {
        continue;
      }
      const oid = findPickOwnerId(h.object);
      if (!oid) continue;
      let worldNormal = null;
      if (h.face?.normal) {
        const nm = new THREE.Matrix3().getNormalMatrix(h.object.matrixWorld);
        const vn = h.face.normal.clone().applyMatrix3(nm).normalize();
        worldNormal = [vn.x, vn.y, vn.z];
      }
      return {
        object_id: oid,
        point: [h.point.x, h.point.y, h.point.z],
        normal: worldNormal,
        distance: h.distance,
        uv: h.uv ? [h.uv.x, h.uv.y] : null,
        face_index: h.faceIndex ?? null,
        instance_id: h.instanceId ?? null,
        ndc: [ndcX, ndcY],
      };
    }
    return { object_id: null, ndc: [ndcX, ndcY] };
  };

  const emitPointerEvent = (evName, domEv, hitInfo) => {
    forwardEvent?.(viewId, {
      name: evName,
      object_id: hitInfo?.object_id ?? null,
      point: hitInfo?.point ?? null,
      normal: hitInfo?.normal ?? null,
      distance: hitInfo?.distance ?? null,
      uv: hitInfo?.uv ?? null,
      face_index: hitInfo?.face_index ?? null,
      instance_id: hitInfo?.instance_id ?? null,
      ndc: hitInfo?.ndc ?? [0, 0],
      button: domEv?.button ?? 0,
      shift_key: Boolean(domEv?.shiftKey),
      ctrl_key: Boolean(domEv?.ctrlKey),
      alt_key: Boolean(domEv?.altKey),
      meta_key: Boolean(domEv?.metaKey),
    });
  };

  const onCanvasPointerDown = (ev) => {
    pointerDownPos = [ev.clientX, ev.clientY];
    const hit = pickAtClient(ev.clientX, ev.clientY);
    if (hit?.object_id) emitPointerEvent("pointer_down", ev, hit);
  };

  const onCanvasPointerUp = (ev) => {
    const hit = pickAtClient(ev.clientX, ev.clientY);
    if (hit?.object_id) emitPointerEvent("pointer_up", ev, hit);
  };

  const onCanvasClick = (ev) => {
    if (pointerDownPos) {
      const dx = ev.clientX - pointerDownPos[0];
      const dy = ev.clientY - pointerDownPos[1];
      if (dx * dx + dy * dy > 36) return;
    }
    const hit = pickAtClient(ev.clientX, ev.clientY);
    emitPointerEvent("pointer_click", ev, hit);
  };

  const onCanvasDblClick = (ev) => {
    const hit = pickAtClient(ev.clientX, ev.clientY);
    if (hit?.object_id) emitPointerEvent("pointer_dblclick", ev, hit);
  };

  const onCanvasPointerMove = (ev) => {
    const now = performance.now();
    if (now - lastHoverEmitMs < hoverThrottleMs) return;
    lastHoverEmitMs = now;
    const hit = pickAtClient(ev.clientX, ev.clientY);
    const nextHover = hit?.object_id || null;
    if (nextHover !== hoveredObjectId) {
      if (hoveredObjectId) {
        emitPointerEvent("pointer_leave", ev, { object_id: hoveredObjectId, ndc: hit?.ndc });
      }
      hoveredObjectId = nextHover;
      canvas.style.cursor = nextHover ? "pointer" : "";
      if (nextHover) {
        emitPointerEvent("pointer_enter", ev, hit);
      }
    }
    if (nextHover) {
      emitPointerEvent("pointer_move", ev, hit);
    }
  };

  const onCanvasPointerLeave = (ev) => {
    if (hoveredObjectId) {
      emitPointerEvent("pointer_leave", ev, { object_id: hoveredObjectId });
      hoveredObjectId = null;
      canvas.style.cursor = "";
    }
  };

  const ensurePointerListeners = () => {
    if (pointerBound) return;
    pointerBound = true;
    canvas.addEventListener("pointerdown", onCanvasPointerDown);
    canvas.addEventListener("pointerup", onCanvasPointerUp);
    canvas.addEventListener("click", onCanvasClick);
    canvas.addEventListener("dblclick", onCanvasDblClick);
    canvas.addEventListener("pointermove", onCanvasPointerMove);
    canvas.addEventListener("pointerleave", onCanvasPointerLeave);
  };

  const registerAnimSpec = (aSpec) => {
    if (!aSpec || !aSpec.id) return;
    const clip = aSpec.clip || {};
    const rt = {
      id: aSpec.id,
      name: clip.name || "",
      duration: Number(clip.duration ?? 1.0),
      tracks: clip.tracks || [],
      loop: aSpec.loop || "once",
      repetitions: aSpec.repetitions ?? null,
      speed: Number(aSpec.speed ?? 1.0),
      playing: Boolean(aSpec.playing),
      time: Number(aSpec.time ?? 0),
      rawTime: Number(aSpec.time ?? 0),
      iterCount: 0,
    };
    animRuntimes.set(rt.id, rt);
    applyAnimationAtTime(rt, rt.time);
    if (rt.playing) ensureLoop();
  };

  const handleOp = (op) => {
    if (ctrlState.disposed) return false;
    switch (op.op) {
      case "add_object": {
        const obj3 = buildObject(op.object);
        const parent = op.parent_id ? objectMap.get(op.parent_id) : scene;
        if (parent) {
          parent.add(obj3);
          if (typeof op.index === "number" && parent.children.length > 1) {
            const cur = parent.children.indexOf(obj3);
            const target = Math.max(0, Math.min(op.index, parent.children.length - 1));
            if (cur >= 0 && cur !== target) {
              parent.children.splice(cur, 1);
              parent.children.splice(target, 0, obj3);
            }
          }
        }
        return true;
      }
      case "reparent_object": {
        const obj3 = objectMap.get(op.object_id);
        const nextParent = op.parent_id ? objectMap.get(op.parent_id) : scene;
        if (!obj3 || !nextParent) return false;
        if (obj3.parent !== nextParent) nextParent.add(obj3);
        if (typeof op.index === "number" && nextParent.children.length > 1) {
          const cur = nextParent.children.indexOf(obj3);
          const target = Math.max(0, Math.min(op.index, nextParent.children.length - 1));
          if (cur >= 0 && cur !== target) {
            nextParent.children.splice(cur, 1);
            nextParent.children.splice(target, 0, obj3);
          }
        }
        return true;
      }
      case "remove_object": {
        const obj3 = objectMap.get(op.object_id);
        if (obj3 && obj3.parent) {
          obj3.parent.remove(obj3);
          unregisterAndReleaseSubtree(obj3);
        }
        return true;
      }
      case "update_object": {
        const obj3 = objectMap.get(op.object_id);
        if (!obj3) return false;
        applyObjectTransform(obj3, op);
        return true;
      }
      case "replace_geometry": {
        const obj3 = objectMap.get(op.object_id);
        if (!obj3 || !op.geometry) return false;
        const oldId = obj3.geometry?.userData?.pfId;
        const nextGeom = buildGeometry(op.geometry);
        retainGeom(op.geometry.id);
        obj3.geometry = nextGeom;
        if (oldId) releaseGeom(oldId);
        return true;
      }
      case "replace_material": {
        const obj3 = objectMap.get(op.object_id);
        if (!obj3 || !op.material) return false;
        const oldId = obj3.material?.userData?.pfId;
        const nextMat = buildMaterial(op.material);
        retainMat(op.material.id);
        obj3.material = nextMat;
        if (oldId) releaseMat(oldId);
        return true;
      }
      case "dispose_geometry": {
        if (op.geometry_id && (geometryRefs.get(op.geometry_id) || 0) === 0) {
          const geom = geometryMap.get(op.geometry_id);
          if (geom) {
            try { geom.dispose(); } catch {}
            geometryMap.delete(op.geometry_id);
          }
        }
        return false;
      }
      case "dispose_material": {
        if (op.material_id && (materialRefs.get(op.material_id) || 0) === 0) {
          const mat = materialMap.get(op.material_id);
          if (mat) {
            for (const tid of Object.values(mat.userData?.pfTexIds || {})) releaseTex(tid);
            try { mat.dispose(); } catch {}
            materialMap.delete(op.material_id);
          }
        }
        return false;
      }
      case "dispose_texture": {
        if (op.texture_id && (textureRefs.get(op.texture_id) || 0) === 0) {
          const tex = textureMap.get(op.texture_id);
          if (tex) {
            try { tex.dispose(); } catch {}
            textureMap.delete(op.texture_id);
          }
        }
        return false;
      }
      case "update_material": {
        const mat = materialMap.get(op.material_id);
        if (!mat || !op.props) return false;
        const p = op.props;
        if (p.color !== undefined && "color" in mat && mat.color) mat.color.set(String(p.color));
        if (p.specular !== undefined && "specular" in mat && mat.specular) mat.specular.set(String(p.specular));
        if (p.shininess !== undefined && "shininess" in mat) mat.shininess = Number(p.shininess);
        if (p.emissive !== undefined && "emissive" in mat && mat.emissive) mat.emissive.set(String(p.emissive));
        if (p.emissive_intensity !== undefined && "emissiveIntensity" in mat) {
          mat.emissiveIntensity = Number(p.emissive_intensity);
        }
        if (p.wireframe !== undefined && "wireframe" in mat) mat.wireframe = Boolean(p.wireframe);
        if (p.flat_shading !== undefined && "flatShading" in mat) mat.flatShading = Boolean(p.flat_shading);
        if (p.opacity !== undefined) {
          mat.opacity = Number(p.opacity);
          if (p.transparent === undefined && mat.opacity < 1.0) mat.transparent = true;
        }
        if (p.transparent !== undefined) mat.transparent = Boolean(p.transparent);
        if (p.alpha_test !== undefined && "alphaTest" in mat) mat.alphaTest = Number(p.alpha_test);
        if (p.depth_write !== undefined) mat.depthWrite = Boolean(p.depth_write);
        if (p.depth_test !== undefined) mat.depthTest = Boolean(p.depth_test);
        if (p.visible !== undefined) mat.visible = Boolean(p.visible);
        if (p.side !== undefined || p.double_sided !== undefined) {
          mat.side = resolveSide(p.side, p.double_sided);
        }
        if (p.roughness !== undefined && "roughness" in mat) mat.roughness = Number(p.roughness);
        if (p.metalness !== undefined && "metalness" in mat) mat.metalness = Number(p.metalness);
        if (p.size !== undefined && "size" in mat) mat.size = Number(p.size);
        if (p.size_attenuation !== undefined && "sizeAttenuation" in mat) {
          mat.sizeAttenuation = Boolean(p.size_attenuation);
        }
        mat.userData.pfTexIds = mat.userData.pfTexIds || {};
        for (const [slot, threeSlot] of Object.entries(TEX_SLOT_MAP)) {
          if (!(slot in p) || !(threeSlot in mat)) continue;
          const nextSpec = p[slot];
          const oldId = mat.userData.pfTexIds[slot];
          if (!nextSpec) {
            mat[threeSlot] = null;
            delete mat.userData.pfTexIds[slot];
            if (oldId) releaseTex(oldId);
          } else {
            const texObj = buildTexture(nextSpec);
            if (texObj) {
              retainTex(nextSpec.id);
              mat[threeSlot] = texObj;
              mat.userData.pfTexIds[slot] = nextSpec.id;
              if (oldId && oldId !== nextSpec.id) releaseTex(oldId);
            }
          }
        }
        mat.needsUpdate = true;
        return true;
      }
      case "update_light": {
        const light = objectMap.get(op.object_id);
        if (!light) return false;
        if (op.color !== undefined && light.color) light.color.set(String(op.color));
        if (op.ground_color !== undefined && light.groundColor) light.groundColor.set(String(op.ground_color));
        if (op.intensity !== undefined) light.intensity = Number(op.intensity);
        if (Array.isArray(op.target) && light.target) {
          light.target.position.set(Number(op.target[0]), Number(op.target[1]), Number(op.target[2]));
          light.target.updateMatrixWorld();
        }
        if (op.angle !== undefined && "angle" in light) light.angle = Number(op.angle);
        if (op.penumbra !== undefined && "penumbra" in light) light.penumbra = Number(op.penumbra);
        if (op.distance !== undefined && "distance" in light) light.distance = Number(op.distance);
        if (op.decay !== undefined && "decay" in light) light.decay = Number(op.decay);
        if (op.shadow !== undefined) applyShadowConfig(light, op.shadow);
        return true;
      }
      case "set_camera": {
        if (!op.camera || !THREE) return false;
        const aspect = ctrlState.width / Math.max(1, ctrlState.height);
        camera = buildCameraFromSpec(op.camera, aspect);
        if (orbitCtrl) {
          orbitCtrl.object = camera;
          orbitCtrl.target.set(...(camera.userData.pfTarget || [0, 0, 0]));
          orbitCtrl.update();
        }
        if (transformCtrl) transformCtrl.camera = camera;
        syncStats();
        return true;
      }
      case "update_camera": {
        if (!camera) return false;
        if (Array.isArray(op.position)) {
          camera.position.set(Number(op.position[0]), Number(op.position[1]), Number(op.position[2]));
        }
        if (Array.isArray(op.up)) {
          camera.up.set(Number(op.up[0]), Number(op.up[1]), Number(op.up[2]));
        }
        if (Array.isArray(op.target)) {
          camera.userData.pfTarget = [Number(op.target[0]), Number(op.target[1]), Number(op.target[2])];
          camera.lookAt(...camera.userData.pfTarget);
          if (orbitCtrl) orbitCtrl.target.set(...camera.userData.pfTarget);
        }
        if (op.fov !== undefined && "fov" in camera) camera.fov = Number(op.fov);
        if (op.zoom !== undefined) camera.zoom = Number(op.zoom);
        if (op.near !== undefined) camera.near = Number(op.near);
        if (op.far !== undefined) camera.far = Number(op.far);
        if (camera.isOrthographicCamera) {
          if (op.auto_aspect !== undefined) camera.userData.pfAutoAspect = Boolean(op.auto_aspect);
          if (op.frustum_height !== undefined) {
            const fh = Number(op.frustum_height);
            camera.userData.pfFrustumHeight = fh;
            const halfH = fh * 0.5;
            const aspect = ctrlState.width / Math.max(1, ctrlState.height);
            camera.top = halfH;
            camera.bottom = -halfH;
            camera.left = -halfH * aspect;
            camera.right = halfH * aspect;
          }
          if (op.left !== undefined) camera.left = Number(op.left);
          if (op.right !== undefined) camera.right = Number(op.right);
          if (op.top !== undefined) camera.top = Number(op.top);
          if (op.bottom !== undefined) camera.bottom = Number(op.bottom);
        }
        camera.updateProjectionMatrix();
        if (orbitCtrl) orbitCtrl.update();
        return true;
      }
      case "set_orbit_controls": {
        setupOrbitControls(op.controls || null);
        return true;
      }
      case "update_orbit_controls": {
        applyOrbitProps(orbitCtrl, op.props);
        return true;
      }
      case "reset_orbit_controls": {
        if (orbitCtrl) {
          orbitCtrl.reset();
          orbitCtrl.update();
          emitOrbitEvent("controls_change");
        }
        return true;
      }
      case "set_transform_controls": {
        setupTransformControls(op.transform_controls || null);
        return true;
      }
      case "update_transform_controls": {
        applyTransformProps(transformCtrl, op.props);
        return true;
      }
      case "model_play_animation": {
        return startModelClip(op.object_id, op.clip, op.loop !== false, op.speed ?? 1.0);
      }
      case "model_stop_animation": {
        const rt = modelRuntimes.get(op.object_id);
        if (rt?.activeAction) {
          rt.activeAction.stop();
          rt.activeAction = null;
        }
        return true;
      }
      case "add_animation": {
        registerAnimSpec(op.animation);
        return true;
      }
      case "remove_animation": {
        animRuntimes.delete(op.anim_id);
        return true;
      }
      case "anim_control": {
        const rt = animRuntimes.get(op.anim_id);
        if (!rt) return false;
        if (op.action === "play") {
          if (rt.rawTime >= rt.duration && rt.loop === "once") rt.rawTime = 0;
          rt.playing = true;
          ensureLoop();
        } else if (op.action === "pause") {
          rt.playing = false;
        } else if (op.action === "stop") {
          rt.playing = false;
          rt.rawTime = 0;
          rt.time = 0;
          rt.iterCount = 0;
          applyAnimationAtTime(rt, 0);
        } else if (op.action === "seek") {
          rt.rawTime = Number(op.time ?? 0);
          rt.time = rt.rawTime;
          applyAnimationAtTime(rt, rt.time);
        } else if (op.action === "config" && op.speed !== undefined) {
          rt.speed = Number(op.speed);
        }
        return true;
      }
      case "update_scene": {
        if (!scene) return false;
        if ("background" in op) {
          scene.background = op.background ? new THREE.Color(String(op.background)) : null;
        }
        if ("fog" in op) applyFogSpec(op.fog);
        if ("environment" in op) applySceneEnvSpec(op.environment);
        return true;
      }
      case "update_renderer": {
        if (!renderer || !THREE) return false;
        if (op.tone_mapping !== undefined) {
          renderer.toneMapping = resolveToneMapping(op.tone_mapping);
          markMaterialsNeedUpdate();
        }
        if (op.tone_mapping_exposure !== undefined) {
          renderer.toneMappingExposure = Number(op.tone_mapping_exposure);
        }
        if (op.shadows_enabled !== undefined) {
          renderer.shadowMap.enabled = Boolean(op.shadows_enabled);
          renderer.shadowMap.needsUpdate = true;
          markMaterialsNeedUpdate();
        }
        return true;
      }
      case "pause": {
        ctrlState.paused = true;
        if (rafId) { cancelAnimationFrame(rafId); rafId = 0; }
        if (loopId) { cancelAnimationFrame(loopId); loopId = 0; }
        return false;
      }
      case "resume": {
        ctrlState.paused = false;
        ensureLoop();
        return true;
      }
      case "request_render": {
        return true;
      }
      case "dispose": {
        controller.dispose();
        return false;
      }
      default:
        return false;
    }
  };

  const onContextLost = (ev) => {
    ev.preventDefault();
    ctrlState.contextLost = true;
    if (rafId) { cancelAnimationFrame(rafId); rafId = 0; }
    if (loopId) { cancelAnimationFrame(loopId); loopId = 0; }
    syncStats();
    forwardEvent?.(viewId, { name: "context_lost", stats: { ...ctrlState } });
  };

  const onContextRestored = () => {
    ctrlState.contextLost = false;
    syncStats();
    forwardEvent?.(viewId, { name: "context_restored", stats: { ...ctrlState } });
    requestRender();
    ensureLoop();
  };

  const onVisibilityChange = () => {
    if (!document.hidden && !ctrlState.paused) {
      requestRender();
      ensureLoop();
    }
  };

  const updateViewportSize = (w, h) => {
    if (!renderer || !camera || ctrlState.disposed) return;
    const nw = Math.max(1, Math.round(w));
    const nh = Math.max(1, Math.round(h));
    if (nw === ctrlState.width && nh === ctrlState.height) return;
    ctrlState.width = nw;
    ctrlState.height = nh;
    renderer.setSize(nw, nh, false);
    const aspect = nw / nh;
    if (camera.isPerspectiveCamera) {
      camera.aspect = aspect;
    } else if (camera.isOrthographicCamera && camera.userData.pfAutoAspect) {
      const halfH = Number(camera.userData.pfFrustumHeight ?? 8.0) * 0.5;
      camera.left = -halfH * aspect;
      camera.right = halfH * aspect;
      camera.top = halfH;
      camera.bottom = -halfH;
    }
    camera.updateProjectionMatrix();
    syncStats();
    requestRender();
  };

  const controller = {
    applyOps(ops, options = {}) {
      if (ctrlState.disposed || !Array.isArray(ops)) return;
      if (!ctrlState.initialized) {
        queuedOps.push(...ops);
        return;
      }
      const tApply0 = performance.now();
      let dirty = false;
      for (const op of ops) {
        if (handleOp(op)) dirty = true;
      }
      const tMutEnd = performance.now();
      syncStats();
      if (dirty) {
        if (options.immediateRender) {
          const rMs = renderNow();
          ctrlState.lastPatchStats = {
            lookupMutateMs: Math.round((tMutEnd - tApply0) * 1000) / 1000,
            renderExecMs: Math.round(rMs * 1000) / 1000,
            applyToRenderMs: Math.round((performance.now() - tApply0) * 1000) / 1000,
          };
        } else {
          ctrlState.lastPatchStats = {
            lookupMutateMs: Math.round((tMutEnd - tApply0) * 1000) / 1000,
            renderExecMs: 0,
            applyToRenderMs: 0,
          };
          requestRender();
        }
      }
    },
    uploadBinaryGeometry(geomId, header, arrayBuffer) {
      if (ctrlState.disposed) return;
      if (!ctrlState.initialized || !THREE) {
        pendingBinary.set(geomId, { header, buffer: arrayBuffer });
        return;
      }
      const existingGeom = geometryMap.get(geomId);
      if (existingGeom) {
        applyBinaryToGeometry(existingGeom, header, arrayBuffer);
        syncStats();
        requestRender();
      } else {
        pendingBinary.set(geomId, { header, buffer: arrayBuffer });
      }
    },
    uploadBinaryTexture(texId, tSpec, arrayBuffer) {
      if (ctrlState.disposed) return;
      if (!ctrlState.initialized || !THREE) {
        pendingTextureBytes.set(texId, { spec: tSpec, buffer: arrayBuffer });
        return;
      }
      const existingTex = textureMap.get(texId);
      if (existingTex) {
        applyBinaryToTexture(existingTex, tSpec, arrayBuffer);
        syncStats();
        requestRender();
      } else {
        pendingTextureBytes.set(texId, { spec: tSpec, buffer: arrayBuffer });
      }
    },
    uploadBinaryInstances(objId, header, arrayBuffer) {
      if (ctrlState.disposed) return;
      if (!ctrlState.initialized || !THREE) {
        pendingInstances.set(objId, { header, buffer: arrayBuffer });
        return;
      }
      const existingMesh = objectMap.get(objId);
      if (existingMesh && existingMesh.isInstancedMesh) {
        applyBinaryToInstances(existingMesh, header, arrayBuffer);
        syncStats();
        requestRender();
      } else {
        pendingInstances.set(objId, { header, buffer: arrayBuffer });
      }
    },
    uploadBinaryGltf(objId, arrayBuffer) {
      if (ctrlState.disposed) return;
      const waiter = pendingGltfWaiters.get(objId);
      if (waiter) {
        pendingGltfWaiters.delete(objId);
        waiter(arrayBuffer);
      } else {
        pendingGltf.set(objId, arrayBuffer);
      }
    },
    getStats() {
      return { ...ctrlState };
    },
    dispose() {
      if (ctrlState.disposed) return;
      ctrlState.disposed = true;
      if (rafId) { cancelAnimationFrame(rafId); rafId = 0; }
      if (loopId) { cancelAnimationFrame(loopId); loopId = 0; }
      if (resizeObs) {
        try { resizeObs.disconnect(); } catch {}
        resizeObs = null;
      }
      if (pointerBound) {
        canvas.removeEventListener("pointerdown", onCanvasPointerDown);
        canvas.removeEventListener("pointerup", onCanvasPointerUp);
        canvas.removeEventListener("click", onCanvasClick);
        canvas.removeEventListener("dblclick", onCanvasDblClick);
        canvas.removeEventListener("pointermove", onCanvasPointerMove);
        canvas.removeEventListener("pointerleave", onCanvasPointerLeave);
        pointerBound = false;
      }
      if (transformCtrl) {
        try { transformCtrl.dispose(); } catch {}
        transformCtrl = null;
      }
      if (orbitCtrl) {
        try { orbitCtrl.dispose(); } catch {}
        orbitCtrl = null;
      }
      canvas.removeEventListener("webglcontextlost", onContextLost);
      canvas.removeEventListener("webglcontextrestored", onContextRestored);
      document.removeEventListener("visibilitychange", onVisibilityChange);
      for (const obj of objectMap.values()) {
        if (obj.shadow?.map) {
          try { obj.shadow.map.dispose(); } catch {}
          obj.shadow.map = null;
        }
      }
      for (const mr of modelRuntimes.values()) {
        if (mr.mixer) mr.mixer.stopAllAction();
        for (const g of mr.resources?.geometries || []) { try { g.dispose(); } catch {} }
        for (const m of mr.resources?.materials || []) { try { m.dispose(); } catch {} }
        for (const t of mr.resources?.textures || []) { try { t.dispose(); } catch {} }
      }
      for (const geom of geometryMap.values()) { try { geom.dispose(); } catch {} }
      for (const mat of materialMap.values()) { try { mat.dispose(); } catch {} }
      for (const tex of textureMap.values()) { try { tex.dispose(); } catch {} }
      modelRuntimes.clear();
      animRuntimes.clear();
      geometryMap.clear();
      geometryRefs.clear();
      materialMap.clear();
      materialRefs.clear();
      textureMap.clear();
      textureRefs.clear();
      objectMap.clear();
      pendingBinary.clear();
      pendingTextureBytes.clear();
      pendingInstances.clear();
      pendingGltf.clear();
      pendingGltfWaiters.clear();
      sceneEnvTexId = null;
      if (renderer) {
        try { renderer.dispose(); } catch {}
        renderer = null;
      }
      if (canvas.parentNode === hostEl) hostEl.removeChild(canvas);
      controllers.delete(viewId);
    },
  };
  controllers.set(viewId, controller);

  canvas.addEventListener("webglcontextlost", onContextLost);
  canvas.addEventListener("webglcontextrestored", onContextRestored);
  document.addEventListener("visibilitychange", onVisibilityChange);

  void loadThree()
    .then(({ THREE: mod, loadMs }) => {
      if (ctrlState.disposed) return;
      THREE = mod;
      ctrlState.loadThreeMs = loadMs;

      const tInit0 = performance.now();
      const sSpec = spec.scene || {};
      const cSpec = spec.camera || {};

      renderer = new THREE.WebGLRenderer({
        canvas,
        antialias: spec.antialias !== false,
        alpha: sSpec.background == null,
        powerPreference: "high-performance",
        preserveDrawingBuffer: true,
      });
      const gl = renderer.getContext();
      if (!gl) throw new Error("WebGL rendering context could not be acquired.");
      ctrlState.webglVersion =
        typeof WebGL2RenderingContext !== "undefined" && gl instanceof WebGL2RenderingContext ? 2 : 1;

      const dprMax = Number(spec.pixel_ratio_max ?? 2);
      renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, dprMax));
      const rSpec = spec.renderer || {};
      const colorSpace = rSpec.output_color_space || spec.output_color_space || "srgb";
      if ("outputColorSpace" in renderer) {
        renderer.outputColorSpace =
          colorSpace === "linear" ? THREE.LinearSRGBColorSpace || THREE.NoColorSpace : THREE.SRGBColorSpace;
      }
      renderer.toneMapping = resolveToneMapping(rSpec.tone_mapping || spec.tone_mapping || "aces");
      renderer.toneMappingExposure = Number(
        rSpec.tone_mapping_exposure ?? spec.tone_mapping_exposure ?? 1.0,
      );
      if (renderer.shadowMap) {
        renderer.shadowMap.enabled = (rSpec.shadows_enabled ?? spec.shadows_enabled) !== false;
        renderer.shadowMap.type = resolveShadowType(rSpec.shadow_type || spec.shadow_type || "pcf_soft");
      }

      const rect = hostEl.getBoundingClientRect();
      const w = spec.responsive && rect.width > 0 ? Math.round(rect.width) : initW;
      const h = spec.responsive && rect.height > 0 ? Math.round(rect.height) : initH;
      ctrlState.width = Math.max(1, w);
      ctrlState.height = Math.max(1, h);
      renderer.setSize(ctrlState.width, ctrlState.height, false);

      scene = new THREE.Scene();
      scene.background = sSpec.background ? new THREE.Color(String(sSpec.background)) : null;
      if (sSpec.fog) applyFogSpec(sSpec.fog);
      if (sSpec.environment) applySceneEnvSpec(sSpec.environment);

      camera = buildCameraFromSpec(cSpec, ctrlState.width / ctrlState.height);

      for (const oSpec of sSpec.objects || []) {
        scene.add(buildObject(oSpec));
      }
      if (spec.orbit_controls) setupOrbitControls(spec.orbit_controls);
      if (spec.transform_controls) setupTransformControls(spec.transform_controls);
      if (spec.interactive) ensurePointerListeners();
      for (const aSpec of spec.animations || []) registerAnimSpec(aSpec);

      ctrlState.webglInitMs = performance.now() - tInit0;
      ctrlState.initialized = true;
      syncStats();

      if (spec.responsive && typeof ResizeObserver !== "undefined") {
        resizeObs = new ResizeObserver((entries) => {
          for (const entry of entries) {
            const cr = entry.contentRect;
            if (cr && cr.width > 0 && cr.height > 0) {
              updateViewportSize(cr.width, cr.height);
            }
          }
        });
        resizeObs.observe(hostEl);
      }

      if (queuedOps.length > 0) {
        const pending = queuedOps.splice(0, queuedOps.length);
        for (const op of pending) handleOp(op);
      }
      renderNow();
      ensureLoop();
    })
    .catch((err) => {
      if (ctrlState.disposed) return;
      const msg = err instanceof Error ? err.message : String(err);
      ctrlState.error = msg;
      ctrlState.initialized = false;
      showFallback(hostEl, msg);
      forwardEvent?.(viewId, { name: "error", message: msg });
    });

  return controller;
}

export function getView3DController(viewId) {
  return controllers.get(viewId) || null;
}

export function disposeView3D(viewId) {
  const ctrl = controllers.get(viewId);
  if (ctrl) ctrl.dispose();
}
