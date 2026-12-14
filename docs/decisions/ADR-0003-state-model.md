# ADR-0003: Two-Tier Reactive State & Safe Client Expressions

**Status:** Accepted (Phase 0)\
**Date:** 2026-12-12

## Context
A central architectural failure in many Python web UI frameworks is routing every trivial UI interaction (opening a dropdown, incrementing a local counter, switching a tab, typing into a field) through a Python server round trip, or conversely pretending arbitrary Python functions run in the browser. PyFront's core philosophy states: *"Python defines the application. The browser owns the frontend."*

## Options Evaluated
1. **Server-Only State (NiceGUI / Reflex default model)**
   - *Pros:* Arbitrary Python works everywhere in callbacks.
   - *Cons:* High interaction latency for local UI changes; server load scales poorly with noisy UI events; degrades on slow networks.
2. **Python-to-JS Transpiler / Skulpt / Pyodide**
   - *Pros:* Lets users write Python that executes in-browser.
   - *Cons:* Heavy runtime payload (Pyodide is multi-MB), brittle semantics mismatch with CPython libraries, or complex compiler edge cases.
3. **Explicit Two-Tier State Model (Browser Signals + Safe Declarative AST vs. Explicit Server Actions)**
   - *Pros:* Zero hidden round trips; crisp mental model; zero arbitrary JS `eval()`; tiny browser runtime.
   - *Cons:* Client-side reactive expressions use an explicit declarative API (`pf.expr`, `sig.set(...)`, `sig.toggle()`) rather than arbitrary inline Python lambdas for browser-only updates.

## Decision
Adopt an **Explicit Two-Tier State Model**:

1. **Client-Side Reactive State (`pf.signal`)**:
   - Declared in Python (`count = pf.signal(0, name="count")`) and instantiated as a SolidJS signal in the browser.
   - Local updates use declarative `ClientAction` descriptors (`count.set(count + 1)`, `is_open.toggle()`, `pf.toggle_theme()`) and reactive `Expr` AST nodes (`pf.text("Clicks: ", count)` or `count * 2`).
   - The browser evaluates `Expr` and `ClientAction` trees via a **strict, whitelisted AST interpreter** (no `eval()`, no `new Function()`, no arbitrary code execution), updating the DOM instantaneously with zero network traffic.
2. **Server-Side State & Callbacks (`pf.server_action` / Python Callables)**:
   - Any Python function (`on_click=handle_submit` or `pf.server_action(handle_submit, read=[count])`) runs on the Python server inside an isolated `Session` via the WebSocket protocol.
   - Server callbacks receive an `EventContext` (`ctx`) with per-session state, requested signal snapshots, and methods to push targeted updates (`ctx.set_signal(...)`, `ctx.notify(...)`, streaming chunks).

## Consequences
- Developers always know whether an interaction executes locally in the browser or triggers a Python server callback.
- Calling `count.value` outside an allowed reactive context raises a clear, helpful error instead of silently returning stale data or triggering hidden network calls.
- Security surface is strictly bounded: client expressions are finite JSON AST nodes (`lit`, `ref`, `op`, `concat`), never executable strings.

## Re-evaluation Trigger
Re-evaluate if developer feedback shows ergonomics friction with `pf.expr` / operator overloading, in which case helper ergonomics (not hidden server round trips or `eval`) will be improved.
