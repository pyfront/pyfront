"""12-feature demo executing inside Pyodide 314.0.8 inside a Web Worker."""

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

import worker_bridge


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


def emit(op: dict):
    worker_bridge.emit_patch(json.dumps(op))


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


count = State(0)
name = State("")
validation_error = State("")
server_msg = State("Idle")
theme = State("light")
heavy_result = State("Not run")
session_id = "pyodide-worker-session"


def validate_name(val: str) -> str:
    clean = val.strip()
    if not clean:
        return "Name is required."
    if len(clean) < 3:
        return "Name must be at least 3 characters."
    return ""


def handle_event(event_json: str) -> None:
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
        import time

        t0 = time.perf_counter()
        total = sum(i * i for i in range(250_000))
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        heavy_result.set(f"sum={total} in {elapsed_ms:.1f}ms")
        emit({"op": "heavy_done", "computeMs": elapsed_ms})
    elif kind == "ask_server":
        asyncio.ensure_future(_ask_server())


async def _ask_server() -> None:
    err = validate_name(name.value)
    validation_error.set(err)
    if err:
        server_msg.set(f"Blocked locally: {err}")
        return
    from js import fetch

    resp = await fetch(
        "/api/greet",
        worker_bridge.make_post_init(
            session_id,
            json.dumps({"name": name.value, "count": count.value}),
        ),
    )
    data = json.loads(await resp.text())
    server_msg.set(data["message"])


count.subscribe(lambda v: emit({"op": "set_text", "id": "counter-text", "value": f"Count: {v}"}))
count.subscribe(lambda v: emit({"op": "set_text", "id": "derived-text", "value": f"Double: {v * 2}"}))
count.subscribe(lambda v: emit({"op": "set_visible", "id": "cond-badge", "visible": v >= 3}))
name.subscribe(lambda v: emit({"op": "set_text", "id": "preview-text", "value": f"Preview: {v}"}))
validation_error.subscribe(lambda v: emit({"op": "set_text", "id": "error-text", "value": v}))
server_msg.subscribe(lambda v: emit({"op": "set_text", "id": "server-msg", "value": v}))
heavy_result.subscribe(lambda v: emit({"op": "set_text", "id": "heavy-text", "value": v}))
validation_error.set(validate_name(name.value))

emit(
    {
        "op": "ready",
        "info": {
            "runtime": "pyodide-worker",
            "implementation": sys.implementation.name,
            "python_version": sys.version.split()[0],
            "platform": sys.platform,
            "execution_mode": "browser_python_web_worker",
            "compat": run_compat_probes(),
        },
    }
)
