# PyFront Alpha Browser & OS Compatibility Matrix

**Scope note:** The runtime-loading Playwright suite ran on **Windows 11 (`Windows-11-10.0.26300-SP0`, `AMD64`)** in Chromium, Firefox, and WebKit. This is not native Safari/macOS coverage. Core Python CI also ran on Ubuntu, Windows, and macOS; physical mobile devices have not been tested.

## Runtime-Loading Playwright Results

| Engine | Version | Runtime-loading cases | Result | Platform |
|---|---:|---:|---|---|
| Chromium | `160.0.8195.19` | 2 | Passed | Windows 11 |
| Firefox | `162.0` | 2 | Passed | Windows 11 |
| WebKit | `27.2` | 2 | Passed | Windows 11 |

The two cases per engine cover cold/warm startup, shell rendering, lifecycle readiness, Python execution, concurrent initialization and RPC, route navigation, cache integrity/version transition, and runtime failure/configuration behavior.

---

## 1. Local Environment Browsers Inspected

| Browser | Binary / Engine Observed | Platform |
|---|---|---|
| Playwright Chromium | `160.0.8195.19` (headless Chromium binary installed) | Windows 11 |
| Google Chrome Desktop | `158.0.8127.108` (`chrome.exe`) | Windows 11 |
| Microsoft Edge Desktop | `159.0.4402.55` (`msedge.exe`) | Windows 11 |
| Mozilla Firefox Desktop | `159.0.1` (`firefox.exe`, tested via Marionette/WebDriver) | Windows 11 |
| Playwright Firefox | `162.0` | Windows 11 |
| Playwright WebKit | `27.2` | Windows 11 |

---

## 2. Subsystem Coverage Matrix

| Feature Area | Playwright Chromium (Win11) | Chrome Desktop (Win11) | Edge Desktop (Win11) | Firefox Desktop (Win11) | Mobile Chromium (`Pixel 7` Emu.) | Linux CI / WSL | macOS / Safari WebKit | Physical Mobile (iOS/Android) |
|---|---|---|---|---|---|---|---|---|
| **Core Pyodide Worker + State + RPC** | **Tested** (`Passed`) | **Tested** (`Passed`) | **Tested** (`Passed`) | **Tested** (`Passed`) | **Tested** (`Passed`) | Core pytest in WSL (`Passed` in G3); CI matrix configured | **Not tested** | **Not tested** |
| **Multipage Router, Forms, Context, Streaming** | **Tested** (`Passed`) | Covered via G3 suite (`Passed`) | Covered via G3 suite (`Passed`) | — | — | CI configured | **Not tested** | **Not tested** |
| **H1 Native Canvas 2D + PNG Export** | **Tested** (`Passed`) | **Tested** (`Passed`) | **Tested** (`Passed`) | **Tested** (`Passed`) | **Tested** (`Passed`) | CI configured | **Not tested** | **Not tested** |
| **H2 Native SVG DOM + Export** | **Tested** (`Passed`) | **Tested** (`Passed`) | **Tested** (`Passed`) | **Tested** (`Passed`) | **Tested** (`Passed`) | CI configured | **Not tested** | **Not tested** |
| **H3 Interactive 2D Editor (Marquee/Handles/Undo)** | **Tested** (`Passed`) | Covered via Chromium | **Tested** (`Passed`) | **Not tested** | **Tested** (`Passed`) | CI configured | **Not tested** | **Not tested** |
| **H4.0–H4.6 WebGL2 3D Engine + Controls + GLTF + Instancing** | **Tested** (`Passed`, SwiftShader/GPU) | **Not separately tested** (Chromium Blink/ANGLE shared) | **Not separately tested** | **Not tested** | **Not tested** | CI configured | **Not tested** | **Not tested** |

---

## 3. Known Platform & Browser Caveats

- **Native Safari / macOS (`Not tested`):** Playwright WebKit was run on Windows, but native Safari and macOS-specific Web Worker, IndexedDB, and WebGL2 behavior remain unverified. Do not advertise Safari/macOS support as verified until those environments are tested.
- **Physical Mobile Devices (`Not tested`):** Touch layout and viewport behavior were tested using Playwright's `Pixel 7` mobile emulation profile, not real iOS/Android hardware memory budgets (~30 MB Pyodide Wasm heap).
- **WebGL `LineBasicMaterial.linewidth`:** WebGL drivers on Windows ANGLE / Chromium clamp line widths above `1.0 px` to `1.0` regardless of Three.js settings (documented in `materials.py` and [h4-2-validation.md](../research/h4-2-validation.md)).
- **3D Rendering Hardware vs Software Rasterization:** Headless CI Chromium uses ANGLE/SwiftShader software rasterization when GPU drivers are unavailable, so raw frame throughput numbers from headless runs reflect software rendering rather than hardware GPU frame rates.
