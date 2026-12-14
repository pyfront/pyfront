"""Two-tier reactive primitives: client Signal/Expr AST and ServerAction."""

from __future__ import annotations

import contextvars
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Generic, TypeVar

T = TypeVar("T")

ALLOWED_OPS = frozenset(
    {"+", "-", "*", "/", "==", "!=", "<", "<=", ">", ">=", "and", "or", "not", "if"}
)


def _to_expr(value: Any) -> Expr:
    if isinstance(value, Expr):
        return value
    if isinstance(value, Signal):
        return value.to_expr()
    return Expr.lit(value)


@dataclass(frozen=True, slots=True)
class Expr:
    """Finite, safe JSON AST expression evaluated in the browser without eval()."""

    ast: dict[str, Any]

    @classmethod
    def lit(cls, value: Any) -> Expr:
        return cls({"kind": "lit", "value": value})

    @classmethod
    def ref(cls, signal_id: str) -> Expr:
        return cls({"kind": "ref", "id": signal_id})

    @classmethod
    def event_value(cls) -> Expr:
        return cls({"kind": "event_value"})

    @classmethod
    def op(cls, operator: str, *args: Any) -> Expr:
        if operator not in ALLOWED_OPS:
            raise ValueError(f"Unsupported reactive operator: {operator!r}")
        return cls({"kind": "op", "op": operator, "args": [_to_expr(a).ast for a in args]})

    @classmethod
    def concat_parts(cls, *parts: Any) -> Expr:
        return cls({"kind": "concat", "parts": [_to_expr(p).ast for p in parts]})

    def to_dict(self) -> dict[str, Any]:
        return self.ast

    def __add__(self, other: Any) -> Expr:
        return Expr.op("+", self, other)

    def __radd__(self, other: Any) -> Expr:
        return Expr.op("+", other, self)

    def __sub__(self, other: Any) -> Expr:
        return Expr.op("-", self, other)

    def __rsub__(self, other: Any) -> Expr:
        return Expr.op("-", other, self)

    def __mul__(self, other: Any) -> Expr:
        return Expr.op("*", self, other)

    def __rmul__(self, other: Any) -> Expr:
        return Expr.op("*", other, self)

    def __truediv__(self, other: Any) -> Expr:
        return Expr.op("/", self, other)

    def __rtruediv__(self, other: Any) -> Expr:
        return Expr.op("/", other, self)

    def __lt__(self, other: Any) -> Expr:
        return Expr.op("<", self, other)

    def __le__(self, other: Any) -> Expr:
        return Expr.op("<=", self, other)

    def __gt__(self, other: Any) -> Expr:
        return Expr.op(">", self, other)

    def __ge__(self, other: Any) -> Expr:
        return Expr.op(">=", self, other)

    def __and__(self, other: Any) -> Expr:
        return Expr.op("and", self, other)

    def __or__(self, other: Any) -> Expr:
        return Expr.op("or", self, other)

    def __invert__(self) -> Expr:
        return Expr.op("not", self)

    def eq(self, other: Any) -> Expr:
        return Expr.op("==", self, other)

    def ne(self, other: Any) -> Expr:
        return Expr.op("!=", self, other)

    def __bool__(self) -> bool:
        raise TypeError(
            "Cannot evaluate reactive Expr as a Python bool. "
            "Use pf.Show(when=expr, ...) or pf.when(expr, a, b) instead."
        )


@dataclass(frozen=True, slots=True)
class ClientAction:
    """Declarative action executed locally in the browser without a server round trip."""

    payload: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return self.payload


@dataclass(frozen=True, slots=True)
class ServerAction:
    """Explicit server-side Python callback binding."""

    handler: Callable[..., Any]
    read: tuple[str, ...] = ()

    def to_descriptor(self, handler_id: str) -> dict[str, Any]:
        return {
            "kind": "server",
            "handler_id": handler_id,
            "read": list(self.read),
        }


Action = ClientAction | ServerAction | Callable[..., Any] | Sequence[ClientAction | ServerAction]


class Signal(Generic[T]):
    """Browser-owned reactive signal declared in Python."""

    def __init__(self, signal_id: str, initial: T) -> None:
        self.id = signal_id
        self.initial = initial

    @property
    def value(self) -> T:
        raise RuntimeError(
            f"Signal({self.id!r}).value cannot be read directly in Python component code "
            "because signals live in the browser. Pass the signal directly to components "
            "(e.g., pf.Text('Count: ', count)), use pf.Show/pf.when, or read "
            "ctx.signals[signal] inside a pf.server_action callback."
        )

    def to_expr(self) -> Expr:
        return Expr.ref(self.id)

    def set(self, value: T | Expr | Signal[Any]) -> ClientAction:
        """Create a browser-local action setting this signal to `value`."""
        return ClientAction(
            {"kind": "set_signal", "id": self.id, "value": _to_expr(value).ast}
        )

    def toggle(self) -> ClientAction:
        """Create a browser-local action toggling a boolean signal."""
        return ClientAction({"kind": "toggle_signal", "id": self.id})

    def bind(self) -> ClientAction:
        """Bind an input event's current value directly to this signal in the browser."""
        return ClientAction(
            {"kind": "set_signal", "id": self.id, "value": Expr.event_value().ast}
        )

    def __add__(self, other: Any) -> Expr:
        return self.to_expr() + other

    def __radd__(self, other: Any) -> Expr:
        return other + self.to_expr()

    def __sub__(self, other: Any) -> Expr:
        return self.to_expr() - other

    def __rsub__(self, other: Any) -> Expr:
        return other - self.to_expr()

    def __mul__(self, other: Any) -> Expr:
        return self.to_expr() * other

    def __rmul__(self, other: Any) -> Expr:
        return other * self.to_expr()

    def __truediv__(self, other: Any) -> Expr:
        return self.to_expr() / other

    def __rtruediv__(self, other: Any) -> Expr:
        return other / self.to_expr()

    def __lt__(self, other: Any) -> Expr:
        return self.to_expr() < other

    def __le__(self, other: Any) -> Expr:
        return self.to_expr() <= other

    def __gt__(self, other: Any) -> Expr:
        return self.to_expr() > other

    def __ge__(self, other: Any) -> Expr:
        return self.to_expr() >= other

    def __and__(self, other: Any) -> Expr:
        return self.to_expr() & other

    def __or__(self, other: Any) -> Expr:
        return self.to_expr() | other

    def __invert__(self) -> Expr:
        return ~self.to_expr()

    def eq(self, other: Any) -> Expr:
        return self.to_expr().eq(other)

    def ne(self, other: Any) -> Expr:
        return self.to_expr().ne(other)

    def __bool__(self) -> bool:
        raise TypeError(
            f"Cannot evaluate Signal({self.id!r}) as a Python bool. "
            "Use pf.Show(when=sig, ...) or ~sig instead."
        )

    def __repr__(self) -> str:
        return f"Signal(id={self.id!r}, initial={self.initial!r})"


@dataclass
class RenderScope:
    """Collects signals created during a single page render."""

    signals: dict[str, Any] = field(default_factory=dict)
    _counter: int = 0

    def register(self, initial: Any, *, name: str | None = None) -> str:
        if name is not None:
            if not name or not name.replace("_", "").replace("-", "").isalnum():
                raise ValueError(f"Invalid signal name: {name!r}")
            if name in self.signals:
                raise ValueError(f"Duplicate signal name in render scope: {name!r}")
            sig_id = name
        else:
            self._counter += 1
            sig_id = f"sig_{self._counter}"
            while sig_id in self.signals:
                self._counter += 1
                sig_id = f"sig_{self._counter}"
        self.signals[sig_id] = initial
        return sig_id


_ACTIVE_SCOPE: contextvars.ContextVar[RenderScope | None] = contextvars.ContextVar(
    "pyfront_render_scope", default=None
)


def current_render_scope() -> RenderScope | None:
    return _ACTIVE_SCOPE.get()


@contextmanager
def render_scope() -> Iterator[RenderScope]:
    """Activate an isolated signal collection scope for a single page render."""
    scope = RenderScope()
    token = _ACTIVE_SCOPE.set(scope)
    try:
        yield scope
    finally:
        _ACTIVE_SCOPE.reset(token)


def signal(initial: T, *, name: str | None = None) -> Signal[T]:
    """Declare a browser-local reactive signal."""
    scope = current_render_scope()
    sig_id = scope.register(initial, name=name) if scope is not None else (name or "sig_detached")
    return Signal(sig_id, initial)


def expr(value: Any) -> Expr:
    """Wrap a value, Signal, or Expr as an Expr AST node."""
    return _to_expr(value)


def event_value() -> Expr:
    """Return an Expr representing the browser DOM event's current value."""
    return Expr.event_value()


def concat(*parts: Any) -> Expr:
    """Concatenate strings and reactive expressions cleanly in the browser."""
    return Expr.concat_parts(*parts)


def when(condition: Any, if_true: Any, if_false: Any) -> Expr:
    """Browser-evaluated ternary conditional expression."""
    return Expr.op("if", condition, if_true, if_false)


def toggle_theme() -> ClientAction:
    """Browser-local action toggling between light and dark themes."""
    return ClientAction({"kind": "toggle_theme"})


def batch(*actions: ClientAction) -> ClientAction:
    """Execute multiple browser-local actions inside a single SolidJS batch."""
    return ClientAction({"kind": "batch", "actions": [a.to_dict() for a in actions]})


def server_action(
    handler: Callable[..., Any],
    *,
    read: Sequence[Signal[Any] | str] = (),
) -> ServerAction:
    """Bind an explicit Python server callback and declare client signals to include."""
    if not callable(handler):
        raise TypeError("server_action handler must be callable.")
    read_ids = tuple(s.id if isinstance(s, Signal) else str(s) for s in read)
    return ServerAction(handler=handler, read=read_ids)
