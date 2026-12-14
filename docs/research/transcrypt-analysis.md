# Transcrypt Analysis (Python-to-JavaScript Compilation)

**Date:** 2026-12-12\
**Status:** Phase A Research (Verified registry & docs; Phase B prototype & host compatibility test pending)

---

## 1. Verified Registry & Package Facts

- **PyPI package:** `transcrypt`
- **Latest version observed (2026-12-12):** `3.9.5`
- **License:** `Apache-2.0`
- **Dependencies (`requires_dist`):** `mypy`
- **Target Python Syntax:** **Python 3.9** (does not natively parse Python 3.10–3.14 syntax additions such as `match`/`case`, `X | Y` union type operators in runtime expressions, or PEP 695 type parameters).
- **Maintenance Status:** Low-maintenance / mature mode (updates focus on minor maintenance rather than tracking modern CPython releases).

---

## 2. Architectural Reality: Compilation vs. Execution

> **Critical Distinction:** Transcrypt compiles Python-authored code into JavaScript ahead of time. **It does not execute Python in the browser.**

- **Execution:** Output runs on V8/SpiderMonkey/JavaScriptCore as generated JS (`__target__/*.js`) with a small JS runtime shim.
- **Bundle Size & Speed:** Very small runtime overhead and near-native JS execution speed, with optional source maps for debugging.
- **Python Fidelity Limits:**
  - Python semantics differ subtly from JS semantics (integer vs float division edge cases, operator overloading flags, dict/list behavior, truthiness differences requiring pragma/runtime helpers).
  - Standard library support is partial; C-extension PyPI packages and many pure-Python PyPI libraries do not transpile cleanly.
  - Because Transcrypt inspects Python's `ast` module on the host interpreter, running `transcrypt==3.9.5` on modern host Python (`3.11` / `3.14`) risks AST node incompatibilities unless pinned or isolated.

---

## 3. Phase B Experimental Findings & Verdict (2026-12-12)

Installed `transcrypt==3.9.5` inside an isolated Python `3.11.15` venv (`experiments/browser-python/transcrypt/.venv`) and compiled/benchmarked the 12-feature prototype in Chromium:
- **Compilation & Wire Size:** Compiled `app.py` cleanly on Python 3.11.15 into `__target__/app.js` + `org.transcrypt.__runtime__.js` + `copy.js` (`15.91 kB` gzipped total over HTTP; `116.20 ms` cold / `64.03 ms` warm; `2.01–3.36 MB` JS heap).
- **Observed Semantic Breaks & Leaks:**
  - Not Python execution in the browser — executes purely as V8 JavaScript.
  - Python `dict` literals compile to JS `dict` objects unsuitable for plain JS DOM APIs without `window.JSON.parse` / `window.Object()`.
  - JS constructors like `window.Headers()` throw `Failed to construct 'Headers': Please use the 'new' operator` unless Transcrypt-specific `__new__()` helpers are used.
  - Identifiers colliding with JS `window` globals or Transcrypt methods are silently mangled (`name` -> `py_name`, `get` -> `py_get`).
  - Anchored to Python 3.9 syntax (`match/case`, `dataclasses`, `typing`, `asyncio`, `decimal` unsupported in our probe).

**Verdict:** Rejected for PyFront ([ADR-0007](../decisions/ADR-0007-browser-python-runtime.md)). Transcrypt is an AOT Python-3.9-subset-to-JS compiler, not browser-executed Python.
