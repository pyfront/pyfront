"""Unit tests for PyFront Phase F browser-native runtime subsystems."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pyfront.browser_runtime.client as pfc
from pyfront.browser_runtime.boundary import collect_client_bundle
from pyfront.browser_runtime.client.browser import _TRANSPORT
from pyfront.browser_runtime.client.reactive import flush_mount_callbacks
from pyfront.browser_runtime.client.vdom import RuntimeRenderer
from pyfront.cli.main import main as cli_main


def _make_renderer() -> tuple[RuntimeRenderer, list[list[dict[str, Any]]]]:
    batches: list[list[dict[str, Any]]] = []
    renderer = RuntimeRenderer(emit_batch=batches.append)
    return renderer, batches


def test_router_matching_nested_persistent_layout_and_guards() -> None:
    _TRANSPORT.configure(send_async=lambda *_a: None, initial_path="/")
    auth_ok = pfc.state(False)
    layout_mounts = 0
    leaf_cleanups: list[str] = []

    def AppShell() -> pfc.VNode:
        nonlocal layout_mounts
        pfc.on_mount(lambda: _inc_layout())
        return pfc.Column(pfc.Text("SHELL"), pfc.Outlet())

    def _inc_layout() -> None:
        nonlocal layout_mounts
        layout_mounts += 1

    def home_view() -> pfc.VNode:
        pfc.on_cleanup(lambda: leaf_cleanups.append("home"))
        return pfc.Text("HOME")

    def user_view(user_id: int) -> pfc.VNode:
        q = pfc.use_search_params()
        pfc.on_cleanup(lambda: leaf_cleanups.append(f"user:{user_id}"))
        return pfc.Text(f"USER:{user_id}:{q.get('tab', 'default')}")

    def admin_guard(match: pfc.RouteMatch) -> str | bool:
        return True if auth_ok.peek() else f"/login?next={match.path}"

    def login_view() -> pfc.VNode:
        return pfc.Text(f"LOGIN:{pfc.use_search_params().get('next', '')}")

    def admin_view() -> pfc.VNode:
        return pfc.Text("ADMIN")

    router = pfc.Router(layout=AppShell)
    router.add_route("/", home_view)
    router.add_route("/users/{user_id:int}", user_view)
    router.add_route("/admin", admin_view, guards=(admin_guard,))
    router.add_route("/login", login_view)

    # Invalid int segment does not match int route
    assert router.match("/users/not-a-number") is None

    renderer, batches = _make_renderer()
    mounted = renderer.mount(router())
    assert layout_mounts == 1
    assert "HOME" in repr(mounted)

    # Navigating to sibling route using same AppShell keeps layout mounted and cleans up home
    pfc.navigate("/users/42?tab=roles")
    assert layout_mounts == 1
    assert "home" in leaf_cleanups
    last_ops = batches[-1]
    assert any("USER:42:roles" in repr(op) for op in last_ops)

    # Guard redirects when unauthorized
    pfc.navigate("/admin")
    assert any("LOGIN:/admin" in repr(op) for op in batches[-1])

    # Guard allows access once authenticated
    auth_ok.set(True)
    pfc.navigate("/admin")
    assert any("ADMIN" in repr(op) for op in batches[-1])


def test_router_without_layout_updates_for_route_and_parameter_changes() -> None:
    _TRANSPORT.configure(send_async=lambda *_a: None, initial_path="/")
    router = pfc.Router()
    router.add_route("/", lambda: pfc.Text("HOME"))
    router.add_route("/about", lambda: pfc.Text("ABOUT"))
    router.add_route("/users/{user_id:int}", lambda user_id: pfc.Text(f"USER:{user_id}"))

    renderer, batches = _make_renderer()
    renderer.mount(router())
    assert "HOME" in repr(batches[-1])

    pfc.navigate("/about")
    assert any("ABOUT" in repr(op) for op in batches[-1])

    pfc.navigate("/users/1")
    assert any("USER:1" in repr(op) for op in batches[-1])
    pfc.navigate("/users/2")
    assert any("USER:2" in repr(op) for op in batches[-1])


def test_context_provider_propagates_across_dynamic_updates() -> None:
    _TRANSPORT.configure(send_async=lambda *_a: None, initial_path="/")
    theme_ctx = pfc.create_context("default")
    page_flag = pfc.state("a")

    def child_reader() -> pfc.VNode:
        val = pfc.use_context(theme_ctx)
        return pfc.Text(f"{val}:{page_flag.value}")

    root = pfc.Provider(
        theme_ctx,
        pfc.Dynamic(child_reader, key_fn=lambda: page_flag.value),
        value="enterprise",
    )
    renderer, batches = _make_renderer()
    mounted = renderer.mount(root)
    assert "enterprise:a" in repr(mounted)

    page_flag.set("b")
    assert any("enterprise:b" in repr(op) for op in batches[-1])
    assert pfc.use_context(theme_ctx) == "default"


def test_form_state_validation_and_async_submission() -> None:
    form = pfc.FormState(
        {
            "name": ("", [pfc.required("Req"), pfc.min_length(3)]),
            "email": ("bad-email", [pfc.email_validator("BadEmail")]),
        },
        form_validator=lambda vals: "Reserved" if vals["name"] == "root" else None,
    )

    assert not form.validate()
    assert form.field("name").error == "Req"
    assert form.field("email").error == "BadEmail"

    form.field("name").set_value("root")
    form.field("email").set_value("root@pyfront.dev")
    assert not form.validate()
    assert form.form_error.value == "Reserved"

    async def _run_submit() -> None:
        captured: dict[str, Any] = {}

        async def _submit_ok(vals: dict[str, Any]) -> None:
            captured.update(vals)

        form.field("name").set_value("Ada")
        ok = await form.submit(_submit_ok)
        assert ok is True
        assert form.submitted.value is True
        assert captured == {"name": "Ada", "email": "root@pyfront.dev"}

        async def _submit_fail(_vals: dict[str, Any]) -> None:
            raise RuntimeError("Server rejected")

        ok_fail = await form.submit(_submit_fail)
        assert ok_fail is False
        assert form.form_error.value == "Server rejected"

    asyncio.run(_run_submit())


def test_use_query_ttl_caching_and_invalidation() -> None:
    pfc.clear_query_cache()
    calls = 0

    async def fetch_items() -> list[str]:
        nonlocal calls
        calls += 1
        return [f"v{calls}"]

    async def _scenario() -> None:
        q1 = pfc.use_query("items", fetch_items, ttl_seconds=60.0, auto_fetch=False)
        res1 = await q1.refetch()
        assert res1 == ["v1"]
        assert q1.from_cache.value is False
        assert calls == 1

        # Second query instance hits cache synchronously on construction
        q2 = pfc.use_query("items", fetch_items, ttl_seconds=60.0, auto_fetch=False)
        assert q2.data.value == ["v1"]
        assert q2.from_cache.value is True
        res2 = await q2.refetch()
        assert res2 == ["v1"]
        assert calls == 1

        # Invalidate removes cached item -> triggers real refetch
        pfc.invalidate_query("items")
        res3 = await q2.refetch()
        assert res3 == ["v2"]
        assert q2.from_cache.value is False
        assert calls == 2

    asyncio.run(_scenario())


def test_for_keyed_reconciliation_emits_surgical_insert_and_remove_ops() -> None:
    items = pfc.state([{"id": "a", "name": "Alpha"}, {"id": "b", "name": "Beta"}])
    disposed: list[str] = []

    def render_row(item: dict[str, str], _idx: int) -> pfc.VNode:
        pfc.on_cleanup(lambda iid=item["id"]: disposed.append(iid))
        return pfc.Card(pfc.Text(item["name"]), key=f"row-{item['id']}")

    root = pfc.For(
        items,
        render_row,
        key_fn=lambda item, _i: item["id"],
        fallback=pfc.Text("Empty", key="empty-fb"),
    )
    renderer, batches = _make_renderer()
    renderer.mount(root)

    # Append third item -> only insert_child, kept items not re-mounted
    items.set(
        [
            {"id": "a", "name": "Alpha"},
            {"id": "b", "name": "Beta"},
            {"id": "c", "name": "Gamma"},
        ]
    )
    assert [op["op"] for op in batches[-1]] == ["insert_child"]
    assert batches[-1][0]["index"] == 2
    assert disposed == []

    # Remove middle item -> remove_child only for row-b, plus disposal of b's Scope
    items.set([{"id": "a", "name": "Alpha"}, {"id": "c", "name": "Gamma"}])
    assert [op["op"] for op in batches[-1]] == ["remove_child"]
    assert batches[-1][0]["node_id"] == "row-b"
    assert disposed == ["b"]

    # Transition to empty renders fallback cleanly
    items.set([])
    assert batches[-1][0]["op"] == "replace_node"
    assert "Empty" in repr(batches[-1][0])


def test_error_boundary_catches_render_and_event_errors_and_resets() -> None:
    def boom_click() -> None:
        raise ValueError("Click failed")

    root = pfc.ErrorBoundary(
        pfc.Button("Boom", on_click=boom_click, key="boom-btn"),
        fallback=lambda exc, reset: pfc.Column(
            pfc.Text(f"Recovered: {exc}"),
            pfc.Button("Reset", on_click=reset, key="reset-btn"),
        ),
        key="eb-1",
    )
    renderer, batches = _make_renderer()
    mounted = renderer.mount(root)
    hid = mounted["children"][0]["events"]["click"]

    renderer.dispatch_event(hid, {"name": "click", "target_id": "boom-btn"})
    assert batches[-1][0]["op"] == "replace_node"
    assert "Recovered: Click failed" in repr(batches[-1][0])

    reset_hid = batches[-1][0]["node"]["children"][0]["children"][1]["events"]["click"]
    renderer.dispatch_event(reset_hid, {"name": "click", "target_id": "reset-btn"})
    assert "Boom" in repr(batches[-1][0])


def test_on_mount_runs_after_mount_and_returns_optional_cleanup() -> None:
    events: list[str] = []

    def widget() -> pfc.VNode:
        def _mounted():
            events.append("mounted")
            return lambda: events.append("cleaned")

        pfc.on_mount(_mounted)
        return pfc.Text("Hi")

    renderer, _ = _make_renderer()
    renderer.mount(widget())
    flush_mount_callbacks()
    assert events == ["mounted"]
    renderer.dispose()
    assert events == ["mounted", "cleaned"]


def test_multipage_example_bundle_and_cli_create_and_check(tmp_path: Path) -> None:
    # Multipage example bundles client/ package files cleanly and excludes server app.py
    client_main = (
        Path(__file__).resolve().parents[2] / "examples" / "multipage-app" / "client" / "main.py"
    )
    entry_mod, files = collect_client_bundle(client_main)
    assert entry_mod == "user_client"
    assert "layout.py" in files
    assert "store.py" in files
    assert "pages/dashboard.py" in files
    assert "pages/users.py" in files
    assert "pages/user_detail.py" in files
    assert "pages/settings.py" in files
    assert "app.py" not in files

    # CLI create & check workflow
    project_dir = tmp_path / "demo_site"
    rc_create = cli_main(["create", str(project_dir)])
    assert rc_create == 0
    assert (project_dir / "app.py").is_file()
    assert (project_dir / "client" / "main.py").is_file()
    assert (project_dir / "pyfront.toml").is_file()
    assert (project_dir / "pyproject.toml").is_file()

    rc_check = cli_main(["check", str(project_dir / "client" / "main.py")])
    assert rc_check == 0
