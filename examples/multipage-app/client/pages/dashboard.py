"""Dashboard page demonstrating lifecycle hooks, Grid, Tabs, keyed For, and ErrorBoundary."""

from __future__ import annotations

from typing import Any

from store import TASKS_STATE, WORKSPACE_CTX, add_task, remove_task

import pyfront as pf


@pf.component
def MetricTile(label: str, value: Any, *, test_id: str) -> pf.VNode:
    return pf.Card(
        pf.Column(
            pf.Text(label, muted=True, size="sm"),
            pf.Heading(value, level=3, test_id=test_id),
            gap="xs",
        ),
        padding="md",
    )


def _unstable_widget(should_crash: pf.State[bool]) -> pf.VNode:
    if should_crash.value:
        raise RuntimeError("Simulated client Python widget error inside ErrorBoundary.")
    return pf.Alert(
        pf.Row(
            pf.Text("Widget executing cleanly inside ErrorBoundary.", test_id="widget-healthy-msg"),
            pf.Button(
                "Trigger Widget Error",
                variant="danger",
                on_click=lambda: _raise_widget_error(),
                test_id="trigger-crash-btn",
            ),
            justify="between",
            align="center",
        ),
        title="Protected Subtree",
        variant="success",
    )


def _raise_widget_error() -> None:
    raise RuntimeError("Simulated runtime exception in Python click handler.")


def dashboard_page() -> pf.VNode:
    ws = pf.use_context(WORKSPACE_CTX)
    draft_task = pf.state("", name="draft_task")
    crash_flag = pf.state(False, name="crash_flag")

    pf.on_mount(lambda: ws.dashboard_mount_count.update(lambda n: n + 1))

    def _add_task_action() -> None:
        val = draft_task.peek().strip()
        if not val:
            return
        add_task(val)
        draft_task.set("")

    def _overview_panel() -> pf.VNode:
        return pf.Column(
            pf.Text(
                "Everything below executes in Pyodide Python with zero backend requests.",
                muted=True,
            ),
            pf.Progress(
                value=lambda: min(100, len(TASKS_STATE.value) * 25),
                max=100,
                label="Sprint Completion",
                test_id="sprint-progress",
            ),
            gap="md",
        )

    def _tasks_panel() -> pf.VNode:
        return pf.Column(
            pf.Row(
                pf.Input(
                    placeholder="Add a client task...",
                    value=draft_task,
                    on_input=lambda ev: draft_task.set(ev.value or ""),
                    test_id="new-task-input",
                ),
                pf.Button("Add Task", on_click=_add_task_action, test_id="add-task-btn"),
                gap="sm",
                align="end",
            ),
            pf.For(
                TASKS_STATE,
                lambda item, _idx: pf.Card(
                    pf.Row(
                        pf.Text(item["title"], test_id=f"task-title-{item['id']}"),
                        pf.Button(
                            "Remove",
                            variant="ghost",
                            on_click=lambda tid=item["id"]: remove_task(tid),
                            test_id=f"remove-task-{item['id']}",
                        ),
                        justify="between",
                        align="center",
                    ),
                    padding="sm",
                    key=item["id"],
                ),
                key_fn=lambda item, _idx: item["id"],
                fallback=pf.Alert(
                    "No client tasks remaining.",
                    variant="info",
                    test_id="tasks-empty",
                ),
                test_id="task-list",
            ),
            gap="md",
        )

    def _recovery_panel() -> pf.VNode:
        return pf.ErrorBoundary(
            _unstable_widget(crash_flag),
            fallback=lambda exc, reset: pf.Alert(
                pf.Column(
                    pf.Text(f"Caught: {exc}", test_id="error-boundary-msg"),
                    pf.Button(
                        "Reset Subtree",
                        variant="secondary",
                        on_click=lambda: (crash_flag.set(False), reset()),
                        test_id="error-boundary-reset",
                    ),
                    gap="sm",
                ),
                title="ErrorBoundary Recovered",
                variant="danger",
                test_id="error-boundary-fallback",
            ),
        )

    return pf.Transition(
        pf.Column(
            pf.Heading("Dashboard Overview", level=1, test_id="page-heading"),
            pf.Grid(
                MetricTile("Runtime", "Pyodide 314.0.8", test_id="metric-runtime"),
                MetricTile(
                    "Active Tasks",
                    lambda: str(len(TASKS_STATE.value)),
                    test_id="metric-tasks",
                ),
                MetricTile(
                    "Dashboard Mounts",
                    lambda: str(ws.dashboard_mount_count.value),
                    test_id="metric-mounts",
                ),
                columns=3,
                gap="md",
            ),
            pf.Tabs(
                [
                    ("overview", "Overview", _overview_panel),
                    ("tasks", "Keyed Tasks", _tasks_panel),
                    ("errors", "Error Boundary", _recovery_panel),
                ],
                test_id="dashboard-tabs",
            ),
            gap="lg",
        ),
        preset="fade",
    )
