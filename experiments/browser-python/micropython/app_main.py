"""12-feature demo executing inside MicroPython 1.29.0-6 on the browser main thread."""

import json
import sys
import time

import js


def _has_mod(name):
    try:
        __import__(name)
        return True
    except Exception:
        return False


def _test_exec(code):
    try:
        ns = {}
        exec(code, ns, ns)
        return bool(ns.get("ok", False))
    except Exception:
        return False


def run_compat_probes():
    probes = {}
    for mod_name in [
        "dataclasses",
        "typing",
        "json",
        "re",
        "asyncio",
        "collections",
        "itertools",
        "functools",
        "datetime",
        "decimal",
        "urllib.parse",
    ]:
        probes[mod_name] = _has_mod(mod_name)

    probes["dataclass_instance"] = _test_exec(
        "import dataclasses\n@dataclasses.dataclass\nclass P:\n x:int\n y:int\np=P(2,3)\nok=(p.x+p.y)==5"
    )
    probes["match_case"] = _test_exec(
        "s=200\nmatch s:\n case 200:\n  ok=True\n case _:\n  ok=False"
    )
    probes["closures_and_lambdas"] = _test_exec(
        "def outer(k):\n return lambda v: v*k\nok = outer(3)(4) == 12"
    )
    ok_tb = False
    try:
        1 / 0
    except ZeroDivisionError as exc:
        ok_tb = "division by zero" in str(exc)
    probes["exception_traceback"] = ok_tb
    return probes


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


stored_count = js.localStorage.getItem("pf_proto_count")
count = State(int(stored_count) if stored_count else 0)
name = State("")
validation_error = State("")
server_msg = State("Idle")
theme = State("light")
heavy_result = State("Not run")
session_id = "mpy-main-" + str(int(js.performance.now() * 1000))


def validate_name(val):
    clean = val.strip()
    if not clean:
        return "Name is required."
    if len(clean) < 3:
        return "Name must be at least 3 characters."
    return ""


def on_inc(_ev=None):
    nxt = count.value + 1
    count.set(nxt)
    js.localStorage.setItem("pf_proto_count", str(nxt))


def on_dec(_ev=None):
    nxt = count.value - 1
    count.set(nxt)
    js.localStorage.setItem("pf_proto_count", str(nxt))


def on_reset(_ev=None):
    count.set(0)
    js.localStorage.setItem("pf_proto_count", "0")


def on_name_input(ev):
    val = ev.target.value
    name.set(val)
    validation_error.set(validate_name(val))


def on_toggle_theme(_ev=None):
    nxt = "dark" if theme.value == "light" else "light"
    theme.set(nxt)
    js.document.documentElement.setAttribute("data-theme", nxt)


async def _do_server_call():
    err = validate_name(name.value)
    validation_error.set(err)
    if err:
        server_msg.set("Blocked locally: " + err)
        return
    req_init = js.JSON.parse(
        json.dumps(
            {
                "method": "POST",
                "headers": {
                    "Content-Type": "application/json",
                    "X-Demo-Session": session_id,
                },
                "body": json.dumps({"name": name.value, "count": count.value}),
            }
        )
    )
    resp = await js.fetch("/api/greet", req_init)
    txt = await resp.text()
    data = json.loads(txt)
    server_msg.set(data["message"])


def on_ask_server(_ev=None):
    import asyncio

    asyncio.create_task(_do_server_call())


def on_heavy(_ev=None):
    t0 = time.ticks_ms()
    total = 0
    for i in range(250000):
        total += i * i
    elapsed = time.ticks_diff(time.ticks_ms(), t0)
    heavy_result.set("sum=" + str(total) + " in " + str(elapsed) + "ms")


root = js.document.getElementById("app")
root.innerHTML = ""

card = js.document.createElement("div")
card.className = "card"

header_row = js.document.createElement("div")
header_row.className = "row between"
title = js.document.createElement("h1")
title.textContent = "PyFront Prototype: MicroPython 1.29 (Main Thread)"
btn_theme = js.document.createElement("button")
btn_theme.id = "btn-theme"
btn_theme.className = "secondary"
btn_theme.textContent = "Toggle Theme"
btn_theme.addEventListener("click", on_toggle_theme)
header_row.appendChild(title)
header_row.appendChild(btn_theme)

counter_el = js.document.createElement("p")
counter_el.id = "counter-text"
derived_el = js.document.createElement("p")
derived_el.id = "derived-text"
derived_el.className = "muted"

cond_el = js.document.createElement("div")
cond_el.id = "cond-badge"
cond_el.className = "badge"
cond_el.textContent = "Conditional unlocked: count >= 3"

btn_row = js.document.createElement("div")
btn_row.className = "row"
for bid, label, fn in [
    ("btn-inc", "Increment", on_inc),
    ("btn-dec", "Decrement", on_dec),
    ("btn-reset", "Reset", on_reset),
    ("btn-heavy", "Heavy Compute", on_heavy),
]:
    b = js.document.createElement("button")
    b.id = bid
    b.textContent = label
    b.addEventListener("click", fn)
    btn_row.appendChild(b)

heavy_el = js.document.createElement("p")
heavy_el.id = "heavy-text"
heavy_el.className = "muted"

input_el = js.document.createElement("input")
input_el.id = "name-input"
input_el.placeholder = "Enter your name (min 3 chars)..."
input_el.addEventListener("input", on_name_input)

preview_el = js.document.createElement("p")
preview_el.id = "preview-text"
preview_el.className = "muted"

error_el = js.document.createElement("p")
error_el.id = "error-text"
error_el.className = "error"

server_row = js.document.createElement("div")
server_row.className = "row"
btn_server = js.document.createElement("button")
btn_server.id = "btn-server"
btn_server.textContent = "Ask Backend Python"
btn_server.addEventListener("click", on_ask_server)
server_row.appendChild(btn_server)

server_el = js.document.createElement("p")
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


def _upd_counter(v):
    counter_el.textContent = "Count: " + str(v)


def _upd_derived(v):
    derived_el.textContent = "Double: " + str(v * 2)


def _upd_cond(v):
    cond_el.style.display = "inline-block" if v >= 3 else "none"


def _upd_preview(v):
    preview_el.textContent = "Preview: " + str(v)


def _upd_err(v):
    error_el.textContent = v


def _upd_srv(v):
    server_el.textContent = v


def _upd_heavy(v):
    heavy_el.textContent = v


count.subscribe(_upd_counter)
count.subscribe(_upd_derived)
count.subscribe(_upd_cond)
name.subscribe(_upd_preview)
validation_error.subscribe(_upd_err)
server_msg.subscribe(_upd_srv)
heavy_result.subscribe(_upd_heavy)
validation_error.set(validate_name(name.value))

compat = run_compat_probes()
js.window.__PROTO_INFO__ = js.JSON.parse(
    json.dumps(
        {
            "runtime": "micropython-main",
            "implementation": sys.implementation.name,
            "python_version": ".".join(str(x) for x in sys.version_info[:3]),
            "platform": sys.platform,
            "execution_mode": "browser_micropython_main_thread",
            "compat": compat,
        }
    )
)
js.window.__PROTO_READY__ = True
