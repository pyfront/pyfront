# Offline & Self-Hosted PyFront Applications

PyFront applications can run fully self-hosted on private networks or offline laptops after runtime and dependency assets are cached locally.

## 1. Fetch Runtime & Client Dependencies Ahead of Time

```bash
pyfront runtime fetch --project
pyfront deps lock
pyfront deps fetch
pyfront doctor
```

Verify `.pyfront/runtime/pyodide/314.0.8` and `.pyfront/packages/314.0.8` pass `verify_pyodide_runtime` and `verify_client_packages`. You can test offline readiness anytime with:

```bash
pyfront deps check
```

## 2. Browser Warm Snapshot Caching

On the first visit, PyFront initializes CPython WebAssembly and stores a validated `PF_SNAP_V1` memory snapshot in browser IndexedDB keyed by runtime version + bundle hash. Subsequent offline or online page loads restore from IndexedDB without re-downloading large runtime binaries.

If IndexedDB storage is corrupted or hits browser quota (`QuotaExceededError`), PyFront automatically clears stale/corrupted snapshots and falls back safely to standard cold initialization.
