# Third-Party Notices & Attribution Inventory

PyFront's original source code is licensed under the **Apache License 2.0** ([LICENSE](LICENSE)). Apache License 2.0 does not override separate upstream licenses belonging to bundled assets, runtime dependencies, or optionally fetched browser runtimes.

For the complete dependency-by-dependency audit covering runtime, dev-only, and build-time packages, see [docs/release/license-audit.md](docs/release/license-audit.md).

---

## 1. Software Bundled Inside Distributed PyFront Packages (`wheel` / `sdist`)

### SolidJS (`solid-js` `1.9.20`) — Archived Legacy Runtime (`packages/python/pyfront/assets/`)

- **Upstream Project:** https://github.com/solidjs/solid (`https://solidjs.com`)
- **Version:** `1.9.20`
- **License:** `MIT`
- **Bundled Location:** Pre-built ESM asset inside `packages/python/pyfront/assets/chunks/` (used only when opting into archived `runtime="legacy"` mode; default PyFront Python-native apps do not load it).
- **Upstream Copyright & License Text (`packages/frontend/node_modules/solid-js/LICENSE`):**

```text
MIT License

Copyright (c) 2016-2025 Ryan Carniato

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

---

## 2. Optional Self-Hosted Browser Runtime Assets (`pyfront runtime fetch`)

These packages are **not** bundled inside PyFront's wheel or source distribution; developers fetch and verify them separately into `.pyfront/runtime/` or the user runtime cache:

### Pyodide (`314.0.8`)
- **Upstream Project:** https://github.com/pyodide/pyodide
- **Source Package:** `registry.npmjs.org/pyodide` (`pyodide-314.0.8.tgz`)
- **License:** `MPL-2.0` (with bundled CPython / WebAssembly runtime components under `PSF-2.0` and respective upstream open-source licenses)
- **Attribution & Compliance Note:** PyFront serves verified, unmodified Pyodide files (`pyodide.mjs`, `pyodide.asm.wasm`, `python_stdlib.zip`, `pyodide-lock.json`). When mirroring or self-hosting `.pyfront/runtime/pyodide/314.0.8/`, preserve upstream `package.json` and license notices. If you distribute modified MPL-covered Pyodide files, Mozilla Public License 2.0 obligations apply to those files.

### Three.js (`0.187.0`)
- **Upstream Project:** https://github.com/mrdoob/three.js
- **Source Package:** `registry.npmjs.org/three` (`three-0.187.0.tgz`)
- **License:** `MIT`
- **Bundled Upstream License Location (when fetched via `--three`):** `.pyfront/runtime/three/0.187.0/LICENSE` (SHA-256 verified by `pyfront runtime verify --three`)
- **Upstream Copyright & License Text (`.pyfront/runtime/three/0.187.0/LICENSE`):**

```text
The MIT License

Copyright © 2010-2026 three.js authors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in
all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

---

## 3. Mandatory Python Runtime Dependencies (`pyproject.toml`)

Installed automatically from PyPI by `pip` or `uv` (not vendored inside PyFront's wheel/sdist):

| Package | Locked Version | License | Copyright Holder (from installed `.dist-info/licenses/`) |
|---|---|---|---|
| **starlette** | `1.10.0` | `BSD-3-Clause` | Copyright © 2018, Encode OSS Ltd (`https://www.encode.io/`) |
| **uvicorn** (`[standard]`) | `0.56.0` | `BSD-3-Clause` | Copyright © 2017-present, Encode OSS Ltd (`https://www.encode.io/`) |
| **anyio** | `4.16.0` | `MIT` | Copyright (c) 2018 Alex Grönholm |
| **click** | `8.5.1` | `BSD-3-Clause` | Copyright 2014 Pallets |
| **h11** | `0.16.0` | `MIT` | Copyright (c) 2016 Nathaniel J. Smith |
| **idna** | `3.22` | `BSD-3-Clause` | Copyright (c) 2013-2026, Kim Davies and contributors |
| **typing-extensions** | `4.16.0` | `PSF-2.0` | Copyright (c) 2001+ Python Software Foundation |
| **httptools** *(extra)* | `0.9.0` | `MIT` | Copyright (c) 2015 MagicStack Inc. |
| **python-dotenv** *(extra)* | `1.2.4` | `BSD-3-Clause` | Copyright (c) 2014 Saurabh Kumar et al. |
| **PyYAML** *(extra)* | `6.0.4` | `MIT` | Copyright (c) 2017-2021 Ingy döt Net; 2006-2016 Kirill Simonov |
| **watchfiles** *(extra)* | `1.3.0` | `MIT` | Copyright (c) 2017-present Samuel Colvin |
| **websockets** *(extra)* | `17.4` | `BSD-3-Clause` | Copyright (c) Aymeric Augustin and contributors |
| **colorama** *(Windows)* | `0.4.6` | `BSD-3-Clause` | Copyright (c) 2010 Jonathan Hartley |
| **uvloop** *(POSIX only extra)* | `0.24.0` | `Apache-2.0 OR MIT` | Copyright (C) 2016-present the uvloop authors and contributors (`uvloop-0.24.0` `.dist-info/licenses/LICENSE-APACHE` & `LICENSE-MIT`; POSIX-only via `uvicorn[standard]`, not vendored in PyFront wheel/sdist). |
