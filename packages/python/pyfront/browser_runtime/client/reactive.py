"""Fine-grained Python reactive primitives executing inside Pyodide (or CPython tests)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from contextlib import contextmanager
from typing import Any, Generic, TypeVar, cast

T = TypeVar("T")

_ACTIVE_COMPUTATION: list[_Subscriber] = []
_ACTIVE_SCOPE: list[Scope] = []
_MOUNT_QUEUE: list[tuple[Scope | None, Callable[[], Any]]] = []
_BATCH_DEPTH = 0
_PENDING_NOTIFY: list[_Subscriber] = []
_PENDING_SET: set[int] = set()


class _Subscriber:
    """Base protocol for reactive computations (Effect / Computed)."""

    def __init__(self) -> None:
        self._sources: set[State[Any] | Computed[Any]] = set()
        self._disposed = False

    def add_source(self, source: State[Any] | Computed[Any]) -> None:
        self._sources.add(source)

    def clear_sources(self) -> None:
        for src in list(self._sources):
            src._unsubscribe(self)
        self._sources.clear()

    def notify(self) -> None:
        raise NotImplementedError

    def dispose(self) -> None:
        self._disposed = True
        self.clear_sources()


def _schedule_notify(sub: _Subscriber) -> None:
    if sub._disposed:
        return
    if _BATCH_DEPTH > 0:
        sid = id(sub)
        if sid not in _PENDING_SET:
            _PENDING_SET.add(sid)
            _PENDING_NOTIFY.append(sub)
        return
    sub.notify()


def _flush_pending() -> None:
    while _PENDING_NOTIFY:
        batch_list = list(_PENDING_NOTIFY)
        _PENDING_NOTIFY.clear()
        _PENDING_SET.clear()
        for sub in batch_list:
            if not sub._disposed:
                sub.notify()


@contextmanager
def batch():
    """Coalesce multiple reactive State mutations into a single flush."""
    global _BATCH_DEPTH
    _BATCH_DEPTH += 1
    try:
        yield
    finally:
        _BATCH_DEPTH -= 1
        if _BATCH_DEPTH == 0:
            _flush_pending()


class Scope:
    """Lifecycle scope managing cleanup of effects, child scopes, and event handlers."""

    def __init__(self, parent: Scope | None = None) -> None:
        self._parent = parent
        self._contexts: dict[int, Any] = {}
        self._cleanups: list[Callable[[], None]] = []
        self._children: list[Scope] = []
        self._disposed = False
        if parent is not None:
            parent._children.append(self)

    def provide_context(self, ctx_id: int, value: Any) -> None:
        self._contexts[ctx_id] = value

    def resolve_context(self, ctx_id: int) -> tuple[bool, Any]:
        cur: Scope | None = self
        while cur is not None:
            if ctx_id in cur._contexts:
                return True, cur._contexts[ctx_id]
            cur = cur._parent
        return False, None

    def on_cleanup(self, fn: Callable[[], None]) -> None:
        if self._disposed:
            fn()
            return
        self._cleanups.append(fn)

    def create_child(self) -> Scope:
        return Scope(parent=self)

    def dispose(self) -> None:
        if self._disposed:
            return
        self._disposed = True
        for child in list(self._children):
            child.dispose()
        self._children.clear()
        for fn in reversed(self._cleanups):
            fn()
        self._cleanups.clear()


def current_scope() -> Scope | None:
    return _ACTIVE_SCOPE[-1] if _ACTIVE_SCOPE else None


@contextmanager
def use_scope(scope: Scope):
    _ACTIVE_SCOPE.append(scope)
    try:
        yield scope
    finally:
        _ACTIVE_SCOPE.pop()


class State(Generic[T]):
    """Browser-executed reactive state container."""

    def __init__(self, initial: T, *, name: str | None = None) -> None:
        self._value: T = initial
        self.name = name
        self._subs: list[_Subscriber] = []

    @property
    def value(self) -> T:
        if _ACTIVE_COMPUTATION:
            sub = _ACTIVE_COMPUTATION[-1]
            if sub not in self._subs:
                self._subs.append(sub)
            sub.add_source(self)
        return self._value

    @value.setter
    def value(self, new_value: T) -> None:
        self.set(new_value)

    def get(self) -> T:
        return self.value

    def peek(self) -> T:
        """Read current value without registering a reactive dependency."""
        return self._value

    def set(self, new_value: T) -> None:
        if self._value != new_value or isinstance(new_value, (list, dict, set)):
            self._value = new_value
            for sub in list(self._subs):
                _schedule_notify(sub)

    def update(self, fn: Callable[[T], T]) -> None:
        self.set(fn(self._value))

    def toggle(self) -> None:
        self.set(not bool(self._value))  # type: ignore[arg-type]

    def _unsubscribe(self, sub: _Subscriber) -> None:
        if sub in self._subs:
            self._subs.remove(sub)

    def __repr__(self) -> str:
        return f"State(value={self._value!r}, name={self.name!r})"


class Computed(_Subscriber, Generic[T]):
    """Derived reactive value recomputed when tracked dependencies change."""

    def __init__(self, fn: Callable[[], T]) -> None:
        super().__init__()
        self._fn = fn
        self._subs: list[_Subscriber] = []
        self._dirty = True
        self._cached: Any = None
        scope = current_scope()
        if scope is not None:
            scope.on_cleanup(self.dispose)

    def _evaluate(self) -> T:
        self.clear_sources()
        _ACTIVE_COMPUTATION.append(self)
        try:
            result = self._fn()
        finally:
            _ACTIVE_COMPUTATION.pop()
        self._cached = result
        self._dirty = False
        return result

    @property
    def value(self) -> T:
        if _ACTIVE_COMPUTATION:
            sub = _ACTIVE_COMPUTATION[-1]
            if sub not in self._subs:
                self._subs.append(sub)
            sub.add_source(self)
        if self._dirty:
            return self._evaluate()
        return self._cached

    def get(self) -> T:
        return self.value

    def notify(self) -> None:
        if self._disposed:
            return
        self._dirty = True
        for sub in list(self._subs):
            _schedule_notify(sub)

    def _unsubscribe(self, sub: _Subscriber) -> None:
        if sub in self._subs:
            self._subs.remove(sub)

    def dispose(self) -> None:
        super().dispose()
        self._subs.clear()


class Effect(_Subscriber):
    """Reactive side-effect re-executed whenever tracked dependencies change."""

    def __init__(self, fn: Callable[[], Any]) -> None:
        super().__init__()
        self._fn = fn
        scope = current_scope()
        self._owner_scope = scope
        if scope is not None:
            scope.on_cleanup(self.dispose)
        self._run()

    def _run(self) -> None:
        if self._disposed:
            return
        self.clear_sources()
        _ACTIVE_COMPUTATION.append(self)
        pushed_scope = False
        if self._owner_scope is not None and current_scope() is not self._owner_scope:
            _ACTIVE_SCOPE.append(self._owner_scope)
            pushed_scope = True
        try:
            self._fn()
        finally:
            if pushed_scope:
                _ACTIVE_SCOPE.pop()
            _ACTIVE_COMPUTATION.pop()

    def notify(self) -> None:
        self._run()


def state(initial: T, *, name: str | None = None) -> State[T]:
    """Create a browser-side reactive state primitive."""
    return State(initial, name=name)


def computed(fn: Callable[[], T]) -> Computed[T]:
    """Create a derived reactive computation."""
    return Computed(fn)


def effect(fn: Callable[[], Any]) -> Effect:
    """Create a tracked reactive side-effect."""
    return Effect(fn)


def on_cleanup(fn: Callable[[], None]) -> None:
    """Register a cleanup callback on the current reactive Scope."""
    scope = current_scope()
    if scope is not None:
        scope.on_cleanup(fn)


def on_mount(fn: Callable[[], Any]) -> None:
    """Schedule a callback to run once the active component tree has mounted."""
    _MOUNT_QUEUE.append((current_scope(), fn))


def flush_mount_callbacks(fallback_scope: Scope | None = None) -> None:
    """Execute queued `on_mount` callbacks for active (non-disposed) scopes."""
    while _MOUNT_QUEUE:
        pending = list(_MOUNT_QUEUE)
        _MOUNT_QUEUE.clear()
        for scope, fn in pending:
            if scope is not None and scope._disposed:
                continue
            target_scope = scope if scope is not None else fallback_scope
            res = fn()
            if callable(res) and target_scope is not None:
                cleanup_fn: Callable[[], Any] = res
                target_scope.on_cleanup(lambda cb=cleanup_fn: cb())
            elif res is not None and hasattr(res, "__await__"):
                try:
                    import asyncio

                    asyncio.ensure_future(cast(Awaitable[Any], res))
                except RuntimeError:
                    pass
