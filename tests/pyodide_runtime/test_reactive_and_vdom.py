"""Unit tests for pure-Python browser reactive primitives and VDOM patch emission."""

from __future__ import annotations

from typing import Any

from pyfront.browser_runtime.client import (
    Button,
    Column,
    Input,
    Page,
    Show,
    Text,
    batch,
    computed,
    effect,
    state,
)
from pyfront.browser_runtime.client.vdom import RuntimeRenderer


def test_state_computed_effect_and_batching() -> None:
    a = state(2)
    b = state(3)
    total = computed(lambda: a.value + b.value)
    observed: list[int] = []

    eff = effect(lambda: observed.append(total.value))
    assert observed == [5]

    with batch():
        a.value = 10
        b.value = 20

    # Batch coalesced both mutations into one effect re-run
    assert observed == [5, 30]
    eff.dispose()
    a.value = 99
    assert observed == [5, 30]


def test_vdom_emits_targeted_patches_and_cleans_up_show_handlers() -> None:
    batches: list[list[dict[str, Any]]] = []
    renderer = RuntimeRenderer(emit_batch=batches.append)

    count = state(0)
    visible = state(False)
    text_val = state("")
    inner_clicks = 0

    def inc(_ev: Any) -> None:
        count.value += 1

    def inner_click(_ev: Any) -> None:
        nonlocal inner_clicks
        inner_clicks += 1

    root = Page(
        Column(
            Text("Count: ", count),
            Button("Inc", on_click=inc),
            Input(value=text_val, on_input=lambda e: text_val.set(str(e.value))),
            Show(
                Button("Inner", on_click=inner_click),
                when=visible,
                fallback=Text("Hidden"),
            ),
        )
    )

    mounted = renderer.mount(root)
    assert len(batches) == 1
    assert batches[0][0]["op"] == "mount"
    assert renderer.handler_count == 2  # inc + input (inner_click not active yet)

    # Trigger local click -> emits ONLY a single set_text patch (no full tree!)
    inc_hid = mounted["children"][0]["children"][1]["events"]["click"]
    renderer.dispatch_event(inc_hid, {"name": "click", "target_id": "pf-0.0.1"})
    assert len(batches) == 2
    assert batches[1] == [
        {"op": "set_text", "node_id": "pf-0.0.0.1:txt", "value": "1"}
    ]

    # Toggle Show -> mounts inner Button + handler_count becomes 3
    visible.set(True)
    assert renderer.handler_count == 3
    assert batches[-1][0]["op"] == "replace_node"

    # Toggle Show off -> disposes inner scope & cleans up inner_click handler!
    visible.set(False)
    assert renderer.handler_count == 2
    assert inner_clicks == 0
