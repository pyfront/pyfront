"""12-feature demo executing inside MicroPython 1.29.0-6 inside a Web Worker."""

import json
import sys
import time

import worker_bridge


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


def emit(op):
    worker_bridge.emit_patch(json.dumps(op))


count = State(0)
name = State("")
validation_error = State("")
server_msg = State("Idle")
theme = State("light")
heavy_result = State("Not run")
session_id = "mpy-worker-session"


def validate_name(val):
    clean = val.strip()
    if not clean:
        return "Name is required."
    if len(clean) < 3:
        return "Name must be at least 3 characters."
    return ""


async def _ask_server():
    err = validate_name(name.value)
    validation_error.set(err)
    if err:
        server_msg.set("Blocked locally: " + err)
        return
    import js

    resp = await js.fetch(
        "/api/greet",
        worker_bridge.make_post_init(
            session_id,
            json.dumps({"name": name.value, "count": count.value}),
        ),
    )
    txt = await resp.text()
    data = json.loads(txt)
    server_msg.set(data["message"])


def handle_event(event_json):
    ev = json.loads(event_json)
    kind = ev.get("kind")
    if kind == "init_storage":
        stored = ev.get("count")
        if stored is not None:
            count.set(int(stored))
        return
    if kind == "inc":
        nxt = count.value + 1
        count.set(nxt)
        emit({"op": "storage_set", "key": "pf_proto_count", "value": str(nxt)})
    elif kind == "dec":
        nxt = count.value - 1
        count.set(nxt)
        emit({"op": "storage_set", "key": "pf_proto_count", "value": str(nxt)})
    elif kind == "reset":
        count.set(0)
        emit({"op": "storage_set", "key": "pf_proto_count", "value": "0"})
    elif kind == "input":
        val = str(ev.get("value", ""))
        name.set(val)
        validation_error.set(validate_name(val))
    elif kind == "toggle_theme":
        nxt = "dark" if theme.value == "light" else "light"
        theme.set(nxt)
        emit({"op": "set_theme", "theme": nxt})
    elif kind == "heavy":
        t0 = time.ticks_ms()
        total = 0
        for i in range(250000):
            total += i * i
        elapsed_ms = time.ticks_diff(time.ticks_ms(), t0)
        heavy_result.set("sum=" + str(total) + " in " + str(elapsed_ms) + "ms")
        emit({"op": "heavy_done", "computeMs": elapsed_ms})
    elif kind == "ask_server":
        import asyncio

        asyncio.create_task(_ask_server())


count.subscribe(lambda v: emit({"op": "set_text", "id": "counter-text", "value": "Count: " + str(v)}))
count.subscribe(lambda v: emit({"op": "set_text", "id": "derived-text", "value": "Double: " + str(v * 2)}))
count.subscribe(lambda v: emit({"op": "set_visible", "id": "cond-badge", "visible": v >= 3}))
name.subscribe(lambda v: emit({"op": "set_text", "id": "preview-text", "value": "Preview: " + str(v)}))
validation_error.subscribe(lambda v: emit({"op": "set_text", "id": "error-text", "value": v}))
server_msg.subscribe(lambda v: emit({"op": "set_text", "id": "server-msg", "value": v}))
heavy_result.subscribe(lambda v: emit({"op": "set_text", "id": "heavy-text", "value": v}))
validation_error.set(validate_name(name.value))

emit(
    {
        "op": "ready",
        "info": {
            "runtime": "micropython-worker",
            "implementation": sys.implementation.name,
            "python_version": ".".join(str(x) for x in sys.version_info[:3]),
            "platform": sys.platform,
            "execution_mode": "browser_micropython_web_worker",
            "compat": run_compat_probes(),
        },
    }
)
