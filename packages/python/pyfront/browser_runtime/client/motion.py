"""Declarative CSS transition primitives respecting prefers-reduced-motion."""

from __future__ import annotations

from typing import Any, Literal

from .components import VNode

MotionPreset = Literal["fade", "slide-up", "scale"]


def Transition(
    *children: Any,
    preset: MotionPreset = "fade",
    duration_ms: int = 180,
    class_name: str | None = None,
    test_id: str | None = None,
    key: str | None = None,
) -> VNode:
    """Apply GPU-friendly CSS enter transition without server round trips."""
    props: dict[str, Any] = {
        "preset": preset,
        "duration_ms": max(0, int(duration_ms)),
    }
    if class_name is not None:
        props["class_name"] = class_name
    if test_id is not None:
        props["test_id"] = test_id
    return VNode(type="Transition", props=props, children=children, key=key)
