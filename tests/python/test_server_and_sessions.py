"""ASGI integration tests: session isolation, sync offloading, and TTL expiry."""

from __future__ import annotations

import threading
import time

from starlette.testclient import TestClient

import pyfront.legacy as pf
from pyfront.server.session import InMemorySessionStore


def test_two_sessions_remain_strictly_isolated() -> None:
    app = pf.App(runtime="legacy")

    @app.page("/")
    def home() -> pf.Element:
        out = pf.signal("init", name="out")

        def bump(ctx: pf.EventContext) -> None:
            n = int(ctx.session.data.get("n", 0)) + 1
            ctx.session.data["n"] = n
            ctx.set_signal(out, f"session_count={n}")

        return pf.Page(pf.Button("Bump", on_click=bump, test_id="bump"), pf.Text(out))

    client = TestClient(app.asgi_app)
    b1 = client.get("/_pyfront/bootstrap?path=/").json()
    b2 = client.get("/_pyfront/bootstrap?path=/").json()
    assert b1["session_id"] != b2["session_id"]

    h1 = b1["tree"]["children"][0]["events"]["click"]["handler_id"]
    h2 = b2["tree"]["children"][0]["events"]["click"]["handler_id"]

    with (
        client.websocket_connect(
            f"/_pyfront/ws?session_id={b1['session_id']}&token={b1['session_token']}"
        ) as ws1,
        client.websocket_connect(
            f"/_pyfront/ws?session_id={b2['session_id']}&token={b2['session_token']}"
        ) as ws2,
    ):
        # Invoke session 1 twice
        for idx in (1, 2):
            ws1.send_json(
                {
                    "v": 1,
                    "type": "event",
                    "request_id": f"s1-{idx}",
                    "handler_id": h1,
                    "event": {"name": "click", "target_id": "pf-0.0"},
                    "signals": {},
                }
            )
            patch1 = ws1.receive_json()
            assert patch1["ops"][0]["value"] == f"session_count={idx}"

        # Session 2 must still start at 1 (no shared state leakage)
        ws2.send_json(
            {
                "v": 1,
                "type": "event",
                "request_id": "s2-1",
                "handler_id": h2,
                "event": {"name": "click", "target_id": "pf-0.0"},
                "signals": {},
            }
        )
        patch2 = ws2.receive_json()
        assert patch2["ops"][0]["value"] == "session_count=1"


def test_sync_callback_offloaded_to_worker_thread_and_non_blocking() -> None:
    app = pf.App(runtime="legacy")
    caller_thread_ids: list[int] = []
    main_thread_id = threading.get_ident()

    @app.page("/")
    def home() -> pf.Element:
        res = pf.signal("", name="res")

        def slow_sync(ctx: pf.EventContext) -> None:
            caller_thread_ids.append(threading.get_ident())
            time.sleep(0.03)
            ctx.set_signal(res, "done")

        return pf.Page(pf.Button("Slow", on_click=slow_sync))

    client = TestClient(app.asgi_app)
    boot = client.get("/_pyfront/bootstrap?path=/").json()
    hid = boot["tree"]["children"][0]["events"]["click"]["handler_id"]

    with client.websocket_connect(
        f"/_pyfront/ws?session_id={boot['session_id']}&token={boot['session_token']}"
    ) as ws:
        ws.send_json(
            {
                "v": 1,
                "type": "event",
                "request_id": "sync-1",
                "handler_id": hid,
                "event": {"name": "click", "target_id": "pf-0.0"},
                "signals": {},
            }
        )
        # Health check remains responsive while sync runs
        health = client.get("/_pyfront/health")
        assert health.status_code == 200
        patch = ws.receive_json()
        assert patch["ops"][0]["value"] == "done"

    assert len(caller_thread_ids) == 1
    assert caller_thread_ids[0] != main_thread_id


def test_session_store_ttl_expiration() -> None:
    store = InMemorySessionStore(ttl_seconds=0.05)
    s = store.create(path="/", handlers={}, signals={"x": 1})
    assert store.get(s.session_id) is not None
    time.sleep(0.08)
    assert store.get(s.session_id) is None
