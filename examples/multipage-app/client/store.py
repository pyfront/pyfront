"""Shared client-side reactive context and task store executing in Pyodide."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pyfront as pf


@dataclass
class WorkspaceContextValue:
    authenticated: pf.State[bool]
    operator_name: pf.State[str]
    layout_mount_count: pf.State[int]
    dashboard_mount_count: pf.State[int]


def create_workspace_state() -> WorkspaceContextValue:
    return WorkspaceContextValue(
        authenticated=pf.state(False, name="auth_authenticated"),
        operator_name=pf.state("Guest", name="operator_name"),
        layout_mount_count=pf.state(0, name="layout_mounts"),
        dashboard_mount_count=pf.state(0, name="dashboard_mounts"),
    )


WORKSPACE_CTX = pf.create_context(create_workspace_state(), name="workspace_ctx")

TASKS_STATE: pf.State[list[dict[str, Any]]] = pf.state(
    [
        {"id": "t1", "title": "Verify Pyodide Web Worker", "status": "done"},
        {"id": "t2", "title": "Test nested Router Outlet", "status": "open"},
    ],
    name="client_tasks",
)
_TASK_SEQ = 2


def add_task(title: str) -> None:
    global _TASK_SEQ
    clean = title.strip()
    if not clean:
        return
    _TASK_SEQ += 1
    TASKS_STATE.update(
        lambda items: [*items, {"id": f"t{_TASK_SEQ}", "title": clean, "status": "open"}]
    )


def remove_task(task_id: str) -> None:
    TASKS_STATE.update(lambda items: [t for t in items if t["id"] != task_id])
