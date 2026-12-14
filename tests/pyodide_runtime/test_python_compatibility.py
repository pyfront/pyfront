"""Python compatibility tests across host CPython (>=3.11) and browser Pyodide (3.14)."""

from __future__ import annotations

import asyncio
import collections
import dataclasses
import functools
import itertools
import json
import re
import socket
import threading
import time
import typing
from pathlib import Path

import httpx
import pytest
import uvicorn
from playwright.sync_api import sync_playwright

import pyfront as pf


def _shared_python_compat_probe() -> dict[str, bool]:
    @dataclasses.dataclass
    class Item:
        label: str
        count: int = 1

    item = Item("alpha", 4)
    def hinted_fn(x: int) -> int:
        return x * 2

    hinted: typing.Callable[[int], int] = hinted_fn
    dq: collections.deque[int] = collections.deque([1, 2, 3])
    dq.append(4)

    def mult(a: int, b: int) -> int:
        return a * b

    double = functools.partial(mult, 2)
    chained = list(itertools.chain([1, 2], [3]))
    parsed = json.loads(json.dumps({"ok": True}))
    matched = bool(re.match(r"^py\w+$", "pyfront"))
    gen_sum = sum(x * x for x in range(5))

    return {
        "dataclass": item.label == "alpha" and item.count == 4,
        "typing_callable": hinted(3) == 6,
        "collections_deque": list(dq) == [1, 2, 3, 4],
        "functools_partial": double(5) == 10,
        "itertools_chain": chained == [1, 2, 3],
        "json_roundtrip": parsed == {"ok": True},
        "re_match": matched,
        "generator_expr": gen_sum == 30,
        "asyncio_available": hasattr(asyncio, "sleep"),
    }


@pytest.mark.browser
def test_host_cpython_and_browser_pyodide_compatibility_parity(tmp_path: Path) -> None:
    host_results = _shared_python_compat_probe()
    assert all(host_results.values()), host_results

    client_py = tmp_path / "client.py"
    client_py.write_text(
        """
import asyncio
import collections
import dataclasses
import functools
import itertools
import json
import re
import typing
import pyfront as pf

def _run_probes() -> dict[str, bool]:
    @dataclasses.dataclass
    class Item:
        label: str
        count: int = 1

    item = Item("alpha", 4)
    def hinted_fn(x: int) -> int:
        return x * 2

    hinted: typing.Callable[[int], int] = hinted_fn
    dq = collections.deque([1, 2, 3])
    dq.append(4)
    double = functools.partial(lambda a, b: a * b, 2)
    chained = list(itertools.chain([1, 2], [3]))
    parsed = json.loads(json.dumps({"ok": True}))
    matched = bool(re.match(r"^py\\w+$", "pyfront"))
    gen_sum = sum(x * x for x in range(5))

    return {
        "dataclass": item.label == "alpha" and item.count == 4,
        "typing_callable": hinted(3) == 6,
        "collections_deque": list(dq) == [1, 2, 3, 4],
        "functools_partial": double(5) == 10,
        "itertools_chain": chained == [1, 2, 3],
        "json_roundtrip": parsed == {"ok": True},
        "re_match": matched,
        "generator_expr": gen_sum == 30,
        "asyncio_available": hasattr(asyncio, "sleep"),
    }

def home():
    res = _run_probes()
    return pf.Page(pf.Text(json.dumps(res), test_id="compat-json"))
""",
        encoding="utf-8",
    )

    app = pf.App(runtime="pyodide", client_file=client_py)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        port = int(s.getsockname()[1])

    server = uvicorn.Server(
        uvicorn.Config(app.asgi_app, host="127.0.0.1", port=port, log_level="warning")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{port}"
    for _ in range(50):
        try:
            if httpx.get(f"{base_url}/_pyfront/health", timeout=0.5).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.05)

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            page.goto(base_url, wait_until="load")
            page.wait_for_function(
                "() => window.__PYFRONT_RUNTIME__?.lifecycle === 'ready'", timeout=60000
            )
            browser_results = json.loads(page.get_by_test_id("compat-json").inner_text())
            assert browser_results == host_results
            browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=5)
