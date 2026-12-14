"""Server-side CPython ASGI application for PyFront Phase D Hello World."""

from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path

import pyfront as pf

app = pf.App(
    title="PyFront — Python-Native Demo",
    runtime="pyodide",
    client_file=Path(__file__).with_name("client.py"),
    client_entry_fn="home",
    loading_title="Starting PyFront...",
    loading_message="Loading browser-side CPython (Pyodide 314.0.8)...",
)


@app.server("greet")
async def greet(name: str, count: int, session: pf.Session) -> dict[str, object]:
    calls = int(session.data.get("greet_calls", 0)) + 1
    session.data["greet_calls"] = calls
    return {
        "message": f"Hello {name}! CPython backend recorded {count} clicks (calls={calls}).",
        "backend_platform": sys.platform,
        "backend_pid": os.getpid(),
        "calls": calls,
    }


@app.server("sync_compute")
def sync_compute(name: str) -> dict[str, str]:
    # Intentionally synchronous to verify threaded offloading via anyio.to_thread.run_sync
    time.sleep(0.02)
    return {
        "message": f"Threaded sync CPython completed for {name}!",
        "thread_name": threading.current_thread().name,
    }


@app.server("fail_demo")
async def fail_demo() -> None:
    raise RuntimeError("Simulated internal server failure (must be sanitized when debug=False).")


if __name__ == "__main__":
    app.run()
