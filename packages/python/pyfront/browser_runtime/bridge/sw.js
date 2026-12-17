// PyFront versioned runtime asset cache. Scoped to immutable framework assets.
const CACHE_PREFIX = "pyfront-runtime-";
const CACHE_NAME = "pyfront-runtime-pyodide-__PYODIDE_VERSION__-three-__THREE_VERSION__-v2";
const RUNTIME_PREFIXES = [
  "/_pyfront/pyodide/__PYODIDE_VERSION__/",
  "/_pyfront/three/__THREE_VERSION__/",
  "/_pyfront/packages/",
];
const inFlight = new Map();
const MAX_CACHE_ENTRIES = 100;

function cacheKey(request) {
  const url = new URL(request.url, self.location.origin);
  return `${url.origin}${url.pathname}`;
}

function isRuntimeRequest(request) {
  if (!request || request.method !== "GET") return false;
  let url;
  try {
    url = new URL(request.url, self.location.origin);
  } catch {
    return false;
  }
  return url.origin === self.location.origin &&
    RUNTIME_PREFIXES.some((prefix) => url.pathname.startsWith(prefix));
}

function validResponse(pathname, response) {
  if (!response || !response.ok || response.status !== 200) return false;
  if (response.type === "opaque") return false;
  const ct = (response.headers.get("content-type") || "").toLowerCase();
  if (pathname.endsWith(".wasm")) return ct.includes("application/wasm");
  if (/\.mjs$|\.js$/.test(pathname)) return ct.includes("javascript");
  if (pathname.endsWith(".json")) return ct.includes("application/json");
  if (pathname.endsWith(".zip")) return ct.includes("zip") || ct.includes("octet-stream");
  return ct.length > 0;
}

async function sha256(buffer) {
  const digest = await crypto.subtle.digest("SHA-256", buffer);
  return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
}

async function openCache() {
  try {
    return await caches.open(CACHE_NAME);
  } catch {
    return null;
  }
}

async function fetchAndCache(request, key, cache, pathname) {
  if (inFlight.has(key)) {
    const shared = await inFlight.get(key);
    return new Response(shared.buffer.slice(0), {
      status: shared.status,
      statusText: shared.statusText,
      headers: shared.headers,
    });
  }
  const promise = (async () => {
    try {
      const network = await fetch(request);
      const clone = network.clone();
      const buffer = await clone.arrayBuffer();
      const headers = new Headers(clone.headers);
      if (validResponse(pathname, network) && buffer.byteLength && cache) {
        try {
          headers.set("X-PyFront-Runtime-Cache", "HIT");
          headers.set("X-PyFront-Cached-Bytes", String(buffer.byteLength));
          headers.set("X-PyFront-Runtime-SHA256", await sha256(buffer));
          await cache.put(key, new Response(buffer.slice(0), {
            status: network.status,
            statusText: network.statusText,
            headers,
          }));
          const keys = await cache.keys();
          for (const oldEntry of keys.slice(0, Math.max(0, keys.length - MAX_CACHE_ENTRIES))) {
            await cache.delete(oldEntry);
          }
        } catch {
          // Cache quota/private-mode failures must not break network execution.
        }
      }
      return {
        buffer,
        status: network.status,
        statusText: network.statusText,
        headers: new Headers(clone.headers),
      };
    } finally {
      inFlight.delete(key);
    }
  })();
  inFlight.set(key, promise);
  const result = await promise;
  return new Response(result.buffer.slice(0), {
    status: result.status,
    statusText: result.statusText,
    headers: result.headers,
  });
}

self.addEventListener("install", (event) => event.waitUntil(self.skipWaiting()));
self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    try {
      for (const name of await caches.keys()) {
        if (name.startsWith(CACHE_PREFIX) && name !== CACHE_NAME) {
          await caches.delete(name);
        }
      }
    } catch {
      // Cache cleanup is best effort.
    }
    if (self.clients?.claim) await self.clients.claim();
  })());
});

self.addEventListener("fetch", (event) => {
  if (!isRuntimeRequest(event.request)) return;
  event.respondWith((async () => {
    const key = cacheKey(event.request);
    const pathname = new URL(event.request.url, self.location.origin).pathname;
    const cache = await openCache();
    if (cache) {
      try {
        const cached = await cache.match(key);
        if (cached) {
          const bytes = await cached.arrayBuffer();
          const expectedDigest = cached.headers.get("X-PyFront-Runtime-SHA256");
          const expectedLength = Number(cached.headers.get("X-PyFront-Cached-Bytes"));
          if (
            bytes.byteLength > 0 &&
            bytes.byteLength === expectedLength &&
            expectedDigest &&
            (await sha256(bytes)) === expectedDigest &&
            validResponse(pathname, cached)
          ) {
            return new Response(bytes, {
              status: cached.status,
              statusText: cached.statusText,
              headers: cached.headers,
            });
          }
          await cache.delete(key);
        }
      } catch {
        // Corrupt/unavailable cache entries fall back to the network.
      }
    }
    return fetchAndCache(event.request, key, cache, pathname);
  })());
});
