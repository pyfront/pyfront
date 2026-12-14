"""Unit tests for Signal/Expr AST, Theme style validation, and Element compilation."""

from __future__ import annotations

import pytest

import pyfront.legacy as pf
from pyfront.core.element import compile_tree
from pyfront.reactive.signals import render_scope
from pyfront.styling.theme import validate_inline_style


def test_signal_value_access_raises_helpful_error() -> None:
    sig = pf.signal(0, name="count")
    with pytest.raises(RuntimeError, match="cannot be read directly in Python"):
        _ = sig.value


def test_signal_bool_raises_type_error() -> None:
    sig = pf.signal(False, name="flag")
    with pytest.raises(TypeError, match="pf.Show"):
        bool(sig)


def test_duplicate_signal_names_in_same_scope_rejected() -> None:
    with render_scope():
        pf.signal(1, name="dup")
        with pytest.raises(ValueError, match="Duplicate signal name"):
            pf.signal(2, name="dup")


def test_expr_ast_and_client_action_serialization() -> None:
    with render_scope() as scope:
        count = pf.signal(2, name="count")
        flag = pf.signal(False, name="flag")
        el = pf.Column(
            pf.Text("Count: ", count),
            pf.Button("Inc", on_click=count.set(count + 1)),
            pf.Show(pf.Text("Visible"), when=~flag),
        )
        tree, handlers = compile_tree(el)

    assert scope.signals == {"count": 2, "flag": False}
    assert handlers == {}
    assert tree["id"] == "pf-0"
    assert tree["children"][0]["id"] == "pf-0.0"
    assert tree["children"][0]["children"][1] == {
        "__pf_expr__": {"kind": "ref", "id": "count"}
    }
    assert tree["children"][1]["events"]["click"] == {
        "kind": "set_signal",
        "id": "count",
        "value": {
            "kind": "op",
            "op": "+",
            "args": [{"kind": "ref", "id": "count"}, {"kind": "lit", "value": 1}],
        },
    }
    assert tree["children"][2]["props"]["when"] == {
        "__pf_expr__": {"kind": "op", "op": "not", "args": [{"kind": "ref", "id": "flag"}]}
    }


def test_server_action_collects_opaque_handler_id() -> None:
    def on_save(ctx: pf.EventContext) -> None:
        ctx.set_signal("status", "ok")

    with render_scope():
        name = pf.signal("", name="name")
        btn = pf.Button("Save", on_click=pf.server_action(on_save, read=[name]))
        tree, handlers = compile_tree(btn)

    binding = tree["events"]["click"]
    assert binding["kind"] == "server"
    assert binding["read"] == ["name"]
    handler_id = binding["handler_id"]
    assert handler_id.startswith("h_")
    assert handler_id in handlers
    assert handlers[handler_id].handler is on_save


def test_inline_style_and_theme_validation_blocks_unsafe_css() -> None:
    assert validate_inline_style({"margin-top": "8px", "z-index": 2}) == {
        "margin-top": "8px",
        "z-index": "2",
    }
    with pytest.raises(ValueError, match="Unsafe CSS"):
        validate_inline_style({"background": "url(javascript:alert(1))"})
    with pytest.raises(ValueError, match="Invalid CSS property"):
        validate_inline_style({"color;evil": "red"})

    bad_theme = pf.Theme(tokens={"color": "red"})
    with pytest.raises(ValueError, match="CSS custom property"):
        bad_theme.validated_tokens()
