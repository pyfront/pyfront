"""12-feature demo executing inside Pyodide 314.0.8 on the browser main thread."""

import asyncio
import collections
import dataclasses
import datetime
import decimal
import functools
import itertools
import json
import re
import sys
import typing
import urllib.parse

from js import document, fetch, localStorage, performance, window
from pyodide.ffi import create_proxy

# --- Tracked proxy registry to prevent PyProxy memory leaks ---
_PROXIES = []


def bind_event(el, event_name: str, fn):
    proxy = create_proxy(fn)
    _PROXIES.append(proxy)
    el.addEventListener(event_name, proxy)


# --- Minimal Python Reactive State & Component Runtime ---
class State:
    def __init__(self, initial):
        self._value = initial
        self._subs = []

    @property
    def value(self):
        return self._value

    def set(self, new_val):
        if self._value != new_val:
            self._value = new_val
            for cb in list(self._subs):
                cb(new_val)

    def subscribe(self, cb):
        self._subs.append(cb)
        cb(self._value)


def run_compat_probes() -> dict:
    probes = {}
    for mod_name, mod_obj in [
        ("dataclasses", dataclasses),
        ("typing", typing),
        ("json", json),
        ("re", re),
        ("asyncio", asyncio),
        ("collections", collections),
        ("itertools", itertools),
        ("functools", functools),
        ("datetime", datetime),
        ("decimal", decimal),
        ("urllib.parse", urllib.parse),
    ]:
        probes[mod_name] = mod_obj is not None

    @dataclasses.dataclass
    class Point:
        x: int
        y: int

    p = Point(2, 3)
    probes["dataclass_instance"] = (p.x + p.y) == 5

    # Python 3.10+ match/case syntax check
    status = 200
    match status:
        case 200:
            probes["match_case"] = True
        case _:
            probes["match_case"] = False

    def outer(k: int):
        return lambda v: v * k

    probes["closures_and_lambdas"] = outer(3)(4) == 12
    probes["exception_traceback"] = False
    try:
        1 / 0
    except ZeroDivisionError as exc:
        probes["exception_traceback"] = "division by zero" in str(exc)

    return probes


# --- Application State (Browser-Executed Python) ---
count = State(int(localStorage.getItem("pf_proto_count") or "0"))
name = State("")
validation_error = State("")
server_msg = State("Idle")
theme = State("light")
heavy_result = State("Not run")
session_id = f"pyodide-main-{int(performance.now() * 1000)}"


def validate_name(val: str) -> str:
    clean = val.strip()
    if not clean:
        return "Name is required."
    if len(clean) < 3:
        return "Name must be at least 3 characters."
    return ""


# --- Handlers (100% Python executing in browser Pyodide) ---
def on_inc(_ev=None):
    nxt = count.value + 1
    count.set(nxt)
    localStorage.setItem("pf_proto_count", str(nxt))


def on_dec(_ev=None):
    nxt = count.value - 1
    count.set(nxt)
    localStorage.setItem("pf_proto_count", str(nxt))


def on_reset(_ev=None):
    count.set(0)
    localStorage.setItem("pf_proto_count", "0")


def on_name_input(ev):
    val = ev.target.value
    name.set(val)
    validation_error.set(validate_name(val))


def on_toggle_theme(_ev=None):
    nxt = "dark" if theme.value == "light" else "light"
    theme.set(nxt)
    document.documentElement.setAttribute("data-theme", nxt)


async def on_ask_server(_ev=None):
    err = validate_name(name.value)
    validation_error.set(err)
    if err:
        server_msg.set(f"Blocked locally: {err}")
        return
    headers = json.dumps(
        {
            "Content-Type": "application/json",
            "X-Demo-Session": session_id,
        }
    )
    payload = json.dumps({"name": name.value, "count": count.value})
    resp = await fetch(
        "/api/greet",
        window.JSON.parse(
            json.dumps(
                {
                    "method": "POST",
                    "headers": json.loads(headers),
                    "body": payload,
                }
            )
        ),
    )
    data = json.loads(await resp.text())
    server_msg.set(data["message"])


def on_heavy(_ev=None):
    t0 = performance.now()
    total = sum(i * i for i in range(250_000))
    elapsed = performance.now() - t0
    heavy_result.set(f"sum={total} in {elapsed:.1f}ms")


# --- Render Component Tree into DOM ---
root = document.getElementById("app")
root.innerHTML = ""

card = document.createElement("div")
card.className = "card"

header_row = document.createElement("div")
header_row.className = "row between"
title = document.createElement("h1")
title.textContent = "PyFront Prototype: Pyodide 314.0.8 (Main Thread)"
btn_theme = document.createElement("button")
btn_theme.id = "btn-theme"
btn_theme.className = "secondary"
btn_theme.textContent = "Toggle Theme"
bind_event(btn_theme, "click", on_toggle_theme)
header_row.appendChild(title)
header_row.appendChild(btn_theme)

counter_el = document.createElement("p")
counter_el.id = "counter-text"
derived_el = document.createElement("p")
derived_el.id = "derived-text"
derived_el.className = "muted"

cond_el = document.createElement("div")
cond_el.id = "cond-badge"
cond_el.className = "badge"
cond_el.textContent = "Conditional unlocked: count >= 3"

btn_row = document.createElement("div")
btn_row.className = "row"
for bid, label, fn in [
    ("btn-inc", "Increment", on_inc),
    ("btn-dec", "Decrement", on_dec),
    ("btn-reset", "Reset", on_reset),
    ("btn-heavy", "Heavy Compute", on_heavy),
]:
    b = document.createElement("button")
    b.id = bid
    b.textContent = label
    bind_event(b, "click", fn)
    btn_row.appendChild(b)

heavy_el = document.createElement("p")
heavy_el.id = "heavy-text"
heavy_el.className = "muted"

input_el = document.createElement("input")
input_el.id = "name-input"
input_el.placeholder = "Enter your name (min 3 chars)..."
bind_event(input_el, "input", on_name_input)

preview_el = document.createElement("p")
preview_el.id = "preview-text"
preview_el.className = "muted"

error_el = document.createElement("p")
error_el.id = "error-text"
error_el.className = "error"

server_row = document.createElement("div")
server_row.className = "row"
btn_server = document.createElement("button")
btn_server.id = "btn-server"
btn_server.textContent = "Ask Backend Python"
bind_event(btn_server, "click", lambda ev: asyncio.ensure_future(on_ask_server(ev)))
server_row.appendChild(btn_server)

server_el = document.createElement("p")
server_el.id = "server-msg"

for node in [
    header_row,
    counter_el,
    derived_el,
    cond_el,
    btn_row,
    heavy_el,
    input_el,
    preview_el,
    error_el,
    server_row,
    server_el,
]:
    card.appendChild(node)
root.appendChild(card)

# Reactive subscriptions
count.subscribe(lambda v: setattr(counter_el, "textContent", f"Count: {v}"))
count.subscribe(lambda v: setattr(derived_el, "textContent", f"Double: {v * 2}"))
count.subscribe(lambda v: setattr(cond_el.style, "display", "inline-block" if v >= 3 else "none"))
name.subscribe(lambda v: setattr(preview_el, "textContent", f"Preview: {v}"))
validation_error.subscribe(lambda v: setattr(error_el, "textContent", v))
server_msg.subscribe(lambda v: setattr(server_el, "textContent", v))
heavy_result.subscribe(lambda v: setattr(heavy_el, "textContent", v))

# Initial validation state
validation_error.set(validate_name(name.value))

# Expose diagnostic metadata for Playwright benchmark verification
compat = run_compat_probes()
window.__PROTO_INFO__ = window.JSON.parse(
    json.dumps(
        {
            "runtime": "pyodide-main",
            "implementation": sys.implementation.name,
            "python_version": sys.version.split()[0],
            "platform": sys.platform,
            "execution_mode": "browser_python_main_thread",
            "compat": compat,
        }
    )
)
window.__PROTO_READY__ = True
