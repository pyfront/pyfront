"""H3.3 Command-Based Undo/Redo History & Transaction Manager for PyFront 2D Graphics.

Avoids full-scene deep copies by recording compact per-object forward/inverse state patches
and coalescing high-frequency interactions (drag, resize, rotate, color scrubs) cleanly.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Protocol

from .reactive import State


class GraphicsCommand(Protocol):
    label: str
    merge_key: str | None
    timestamp: float

    def execute(self) -> None: ...

    def undo(self) -> None: ...

    def try_merge(self, newer: GraphicsCommand) -> bool: ...


@dataclass(slots=True)
class GeometryCommand:
    """Undoable geometry/transform snapshot patch for one or more graphics objects."""

    adapter: Any
    before: dict[str, dict[str, Any]]
    after: dict[str, dict[str, Any]]
    label: str = "Transform"
    merge_key: str | None = None
    timestamp: float = field(default_factory=time.monotonic)

    def execute(self) -> None:
        for nid, snap in self.after.items():
            node = self.adapter.get_node(nid)
            if node is not None:
                self.adapter.apply_geometry(node, snap)

    def undo(self) -> None:
        for nid, snap in self.before.items():
            node = self.adapter.get_node(nid)
            if node is not None:
                self.adapter.apply_geometry(node, snap)

    def try_merge(self, newer: GraphicsCommand) -> bool:
        if not isinstance(newer, GeometryCommand):
            return False
        if self.merge_key is None or self.merge_key != newer.merge_key:
            return False
        if set(self.after.keys()) != set(newer.before.keys()):
            return False
        self.after = {k: dict(v) for k, v in newer.after.items()}
        self.timestamp = newer.timestamp
        return True


@dataclass(slots=True)
class StyleCommand:
    """Undoable styling patch (fill, stroke, opacity, stroke_width) with optional merge."""

    adapter: Any
    before: dict[str, dict[str, Any]]
    after: dict[str, dict[str, Any]]
    label: str = "Style"
    merge_key: str | None = None
    timestamp: float = field(default_factory=time.monotonic)

    def execute(self) -> None:
        for nid, style_map in self.after.items():
            node = self.adapter.get_node(nid)
            if node is not None:
                self.adapter.apply_style(node, style_map)

    def undo(self) -> None:
        for nid, style_map in self.before.items():
            node = self.adapter.get_node(nid)
            if node is not None:
                self.adapter.apply_style(node, style_map)

    def try_merge(self, newer: GraphicsCommand) -> bool:
        if not isinstance(newer, StyleCommand):
            return False
        if self.merge_key is None or self.merge_key != newer.merge_key:
            return False
        if set(self.after.keys()) != set(newer.before.keys()):
            return False
        self.after = {k: dict(v) for k, v in newer.after.items()}
        self.timestamp = newer.timestamp
        return True


@dataclass(slots=True)
class CallbackCommand:
    """Lightweight inverse-closure command for structural/layer/group mutations."""

    label: str
    do_fn: Callable[[], Any]
    undo_fn: Callable[[], Any]
    merge_key: str | None = None
    timestamp: float = field(default_factory=time.monotonic)

    def execute(self) -> None:
        self.do_fn()

    def undo(self) -> None:
        self.undo_fn()

    def try_merge(self, newer: GraphicsCommand) -> bool:
        return False


@dataclass(slots=True)
class CompositeCommand:
    """Atomic transaction grouping multiple commands into one undo/redo step."""

    label: str
    commands: list[GraphicsCommand]
    merge_key: str | None = None
    timestamp: float = field(default_factory=time.monotonic)

    def execute(self) -> None:
        for cmd in self.commands:
            cmd.execute()

    def undo(self) -> None:
        for cmd in reversed(self.commands):
            cmd.undo()

    def try_merge(self, newer: GraphicsCommand) -> bool:
        return False


class HistoryManager:
    """Reactive command-based Undo/Redo manager supporting transactions and merging."""

    def __init__(self, *, max_entries: int = 200, merge_window_s: float = 0.75) -> None:
        self.max_entries = max(1, int(max_entries))
        self.merge_window_s = max(0.0, float(merge_window_s))
        self._undo_stack: list[GraphicsCommand] = []
        self._redo_stack: list[GraphicsCommand] = []
        self._tx_depth: int = 0
        self._tx_label: str = "Transaction"
        self._tx_buffer: list[GraphicsCommand] = []

        self.can_undo: State[bool] = State(False, name="history_can_undo")
        self.can_redo: State[bool] = State(False, name="history_can_redo")
        self.undo_count: State[int] = State(0, name="history_undo_count")
        self.redo_count: State[int] = State(0, name="history_redo_count")
        self.last_action: State[str] = State("", name="history_last_action")

    def _sync_states(self, action_text: str | None = None) -> None:
        self.undo_count.set(len(self._undo_stack))
        self.redo_count.set(len(self._redo_stack))
        self.can_undo.set(len(self._undo_stack) > 0)
        self.can_redo.set(len(self._redo_stack) > 0)
        if action_text is not None:
            self.last_action.set(action_text)

    def execute(self, cmd: GraphicsCommand) -> None:
        """Execute `cmd` immediately and record it in history (or current transaction)."""
        cmd.execute()
        self.record(cmd)

    def record(self, cmd: GraphicsCommand) -> None:
        """Record an already-applied command (e.g. finished drag) without double-executing."""
        if self._tx_depth > 0:
            self._tx_buffer.append(cmd)
            return

        self._redo_stack.clear()
        if (
            self._undo_stack
            and cmd.merge_key is not None
            and (cmd.timestamp - self._undo_stack[-1].timestamp) <= self.merge_window_s
            and self._undo_stack[-1].try_merge(cmd)
        ):
            self._sync_states(cmd.label)
            return

        self._undo_stack.append(cmd)
        if len(self._undo_stack) > self.max_entries:
            overflow = len(self._undo_stack) - self.max_entries
            del self._undo_stack[:overflow]
        self._sync_states(cmd.label)

    @contextmanager
    def transaction(self, label: str = "Edit"):
        """Group all commands recorded inside this block into one Undo/Redo step."""
        self._tx_depth += 1
        if self._tx_depth == 1:
            self._tx_label = label
            self._tx_buffer = []
        try:
            yield
        except Exception:
            if self._tx_depth == 1:
                for cmd in reversed(self._tx_buffer):
                    cmd.undo()
                self._tx_buffer.clear()
            raise
        finally:
            self._tx_depth -= 1
            if self._tx_depth == 0 and self._tx_buffer:
                cmds = list(self._tx_buffer)
                self._tx_buffer.clear()
                grouped: GraphicsCommand = (
                    cmds[0]
                    if len(cmds) == 1
                    else CompositeCommand(label=self._tx_label, commands=cmds)
                )
                self.record(grouped)

    def undo(self) -> bool:
        if not self._undo_stack:
            return False
        cmd = self._undo_stack.pop()
        cmd.undo()
        self._redo_stack.append(cmd)
        self._sync_states(f"Undo: {cmd.label}")
        return True

    def redo(self) -> bool:
        if not self._redo_stack:
            return False
        cmd = self._redo_stack.pop()
        cmd.execute()
        self._undo_stack.append(cmd)
        self._sync_states(f"Redo: {cmd.label}")
        return True

    def clear(self) -> None:
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._tx_buffer.clear()
        self._tx_depth = 0
        self._sync_states("")


__all__ = [
    "CallbackCommand",
    "CompositeCommand",
    "GeometryCommand",
    "GraphicsCommand",
    "HistoryManager",
    "StyleCommand",
]
