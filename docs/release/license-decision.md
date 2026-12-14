# License Decision Record: Apache License 2.0 Adopted

**Decision:** **Apache License 2.0 (`Apache-2.0`)** approved and adopted for all original PyFront code in `the repository root`.

## Comparison Summary

| Aspect | MIT License | Apache License 2.0 *(Adopted)* |
|---|---|---|
| **Patent Grant** | Implicit at best | Explicit patent license + defensive patent retaliation clause |
| **Contributors** | Informal | Explicit contribution license (`Section 5`) aligned with Apache-2.0 contributors |
| **Compatibility with PyFront Dependencies** | Compatible with Starlette/Uvicorn (BSD-3), Three.js (MIT), Pyodide (MPL-2.0) | Compatible with Starlette/Uvicorn (BSD-3), Three.js (MIT), SolidJS (MIT), and Pyodide (MPL-2.0 as unmodified separate files) |

## Actions Completed
1. Added root [LICENSE](../../LICENSE) containing the verbatim official **Apache License, Version 2.0 (January 2004)** text without invented legal entities or MIT terms.
2. Updated [pyproject.toml](../../pyproject.toml) to PEP 639 `license = "Apache-2.0"` and `license-files = ["LICENSE", "THIRD_PARTY_NOTICES.md"]`.
3. Expanded [THIRD_PARTY_NOTICES.md](../../THIRD_PARTY_NOTICES.md) with full MIT notice text for bundled SolidJS legacy runtime assets and Three.js `0.187.0`, alongside Pyodide `314.0.8` (`MPL-2.0`), Starlette, and Uvicorn attributions.
