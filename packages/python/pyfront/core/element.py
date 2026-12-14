"""Immutable Element IR and deterministic tree compilation."""

from __future__ import annotations

import secrets
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from pyfront.reactive.signals import Action, ClientAction, Expr, ServerAction, Signal


@dataclass(frozen=True, slots=True)
class Element:
    """Serializable intermediate representation of a PyFront UI node."""

    type: str
    props: dict[str, Any] = field(default_factory=dict)
    events: dict[str, Action] = field(default_factory=dict)
    children: tuple[Any, ...] = ()
    slots: dict[str, Element] = field(default_factory=dict)
    key: str | None = None


def _serialize_value(value: Any) -> Any:
    if isinstance(value, Signal):
        return {"__pf_expr__": value.to_expr().ast}
    if isinstance(value, Expr):
        return {"__pf_expr__": value.ast}
    if isinstance(value, Element):
        raise TypeError(
            "Unexpected Element inside prop value; pass Elements as children or named slots."
        )
    if isinstance(value, (list, tuple)):
        return [_serialize_value(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _serialize_value(v) for k, v in value.items()}
    return value


def _serialize_action(
    action: Action,
    handlers: dict[str, ServerAction],
) -> dict[str, Any] | list[dict[str, Any]]:
    if isinstance(action, ClientAction):
        return action.to_dict()
    if isinstance(action, ServerAction):
        handler_id = f"h_{secrets.token_urlsafe(12)}"
        handlers[handler_id] = action
        return action.to_descriptor(handler_id)
    if callable(action):
        wrapped = ServerAction(handler=action, read=())
        handler_id = f"h_{secrets.token_urlsafe(12)}"
        handlers[handler_id] = wrapped
        return wrapped.to_descriptor(handler_id)
    if isinstance(action, Sequence) and not isinstance(action, (str, bytes)):
        result: list[dict[str, Any]] = []
        for item in action:
            if isinstance(item, ClientAction):
                result.append(item.to_dict())
            elif isinstance(item, ServerAction):
                handler_id = f"h_{secrets.token_urlsafe(12)}"
                handlers[handler_id] = item
                result.append(item.to_descriptor(handler_id))
            elif callable(item):
                wrapped = ServerAction(handler=item, read=())
                handler_id = f"h_{secrets.token_urlsafe(12)}"
                handlers[handler_id] = wrapped
                result.append(wrapped.to_descriptor(handler_id))
            else:
                raise TypeError(f"Unsupported action item in sequence: {item!r}")
        return result
    raise TypeError(f"Unsupported event action: {action!r}")


def compile_tree(
    root: Element,
) -> tuple[dict[str, Any], dict[str, ServerAction]]:
    """Serialize an Element tree to protocol JSON and collect server event handlers."""
    handlers: dict[str, ServerAction] = {}

    def _visit(node: Element, path_id: str) -> dict[str, Any]:
        node_id = node.key or path_id
        serialized_props = {
            k: _serialize_value(v) for k, v in node.props.items() if v is not None
        }
        serialized_events = {
            event_name: _serialize_action(binding, handlers)
            for event_name, binding in node.events.items()
            if binding is not None
        }

        serialized_children: list[Any] = []
        for idx, child in enumerate(node.children):
            if isinstance(child, Element):
                serialized_children.append(_visit(child, f"{path_id}.{idx}"))
            elif isinstance(child, (Signal, Expr)):
                serialized_children.append(_serialize_value(child))
            else:
                serialized_children.append(str(child))

        out: dict[str, Any] = {
            "id": node_id,
            "type": node.type,
            "props": serialized_props,
            "events": serialized_events,
            "children": serialized_children,
        }
        if node.slots:
            out["slots"] = {
                slot_name: _visit(slot_el, f"{path_id}.slot:{slot_name}")
                for slot_name, slot_el in node.slots.items()
            }
        return out

    return _visit(root, "pf-0"), handlers
