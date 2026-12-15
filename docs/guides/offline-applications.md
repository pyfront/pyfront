# Offline & Self-Hosted PyFront Applications

PyFront applications can run on private networks or air-gapped machines after runtime and browser dependency assets have been fetched and verified.

## 1. Prepare All Resources Ahead of Time

Use `pyfront setup` (pass `--project` to keep assets inside `./.pyfront/`, or omit it to use your shared user cache):

```bash
pyfront setup --project --yes
pyfront doctor
```

To include optional Three.js `0.187.0` as well as Pyodide `314.0.8` and declared `[client].dependencies`:

```bash
pyfront setup --all --project --yes
```

*(Lower-level commands `pyfront runtime fetch`, `pyfront deps lock`, and `pyfront deps fetch` remain supported for custom air-gapped archive/wheelhouse pipelines.)*

## 2. Offline Execution & Validation

Run in strict zero-network mode:

```bash
pyfront dev app:app --offline
```

To enforce read-only validation without downloading or updating lockfiles even when online:

```bash
pyfront dev app:app --no-auto-setup
```

If any required runtime file or browser wheel is missing or corrupted, `pyfront dev` fails before starting Uvicorn and reports the exact recovery command.

## 3. `--locked` vs. `--frozen` Modes

Both `pyfront setup` and `pyfront dev` distinguish these two modes:

- **`--locked`:** Requires an existing `pyfront.lock.json` that strictly matches `pyfront.toml` (`[client].dependencies`, `preload`, and `[runtime]`). Fails on missing or drifted lockfiles and never rewrites them.
- **`--frozen`:** Requires a structurally valid `pyfront.lock.json` and installs/verifies that exact resolved package set as-is without re-resolving or modifying the lockfile—even if `pyfront.toml` has unrelated edits.

```bash
pyfront dev app:app --locked --offline
pyfront dev app:app --frozen --offline
```

## 4. Browser Warm Snapshot Caching

On the first visit, PyFront initializes CPython WebAssembly and stores a validated `PF_SNAP_V1` memory snapshot in browser IndexedDB keyed by runtime version and bundle hash. Subsequent page loads restore from IndexedDB without re-downloading large runtime binaries.

If IndexedDB storage is corrupted or hits browser quota (`QuotaExceededError`), PyFront clears stale snapshots and falls back cleanly to standard cold initialization.
