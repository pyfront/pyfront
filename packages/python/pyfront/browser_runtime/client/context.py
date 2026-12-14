"""Scoped reactive context (`create_context`, `Provider`, `use_context`)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, Generic, TypeVar

from .components import VNode
from .reactive import current_scope

T = TypeVar("T")

_CONTEXT_STACKS: dict[int, list[Any]] = {}


class Context(Generic[T]):
    """Typed context token for passing shared reactive state down a component tree."""

    def __init__(self, default: T, *, name: str = "") -> None:
        self.default = default
        self.name = name

    @contextmanager
    def provide(self, value: T) -> Iterator[T]:
        key = id(self)
        stack = _CONTEXT_STACKS.setdefault(key, [])
        stack.append(value)
        try:
            yield value
        finally:
            stack.pop()
            if not stack:
                _CONTEXT_STACKS.pop(key, None)


def create_context(default: T, *, name: str = "") -> Context[T]:
    """Create a scoped context with a fallback default value."""
    return Context(default, name=name)


def use_context(ctx: Context[T]) -> T:
    """Read the nearest ancestor `Provider` value for `ctx`, or `ctx.default`."""
    stack = _CONTEXT_STACKS.get(id(ctx))
    if stack:
        return stack[-1]
    scope = current_scope()
    if scope is not None:
        found, value = scope.resolve_context(id(ctx))
        if found:
            return value
    return ctx.default


def Provider(ctx: Context[T], *children: Any, value: T, key: str | None = None) -> VNode:
    """Provide `value` to descendant components rendered inside `*children`."""
    return VNode(
        type="Provider",
        props={"_ctx": ctx, "_value": value},
        children=children,
        key=key,
    )
