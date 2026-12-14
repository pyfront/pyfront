"""Persistent multipage application shell layout executing in Pyodide."""

from __future__ import annotations

from store import WORKSPACE_CTX

import pyfront as pf


def AppLayout() -> pf.VNode:
    ws = pf.use_context(WORKSPACE_CTX)
    theme_label = pf.state("Dark Theme" if pf.browser.document.theme == "light" else "Light Theme")

    pf.on_mount(lambda: ws.layout_mount_count.update(lambda n: n + 1))

    def _toggle_theme() -> None:
        nxt = pf.browser.document.toggle_theme()
        theme_label.set("Light Theme" if nxt == "dark" else "Dark Theme")

    def _toggle_auth() -> None:
        ws.authenticated.toggle()
        is_in = ws.authenticated.peek()
        ws.operator_name.set("Admin" if is_in else "Guest")
        pf.push_toast(
            "Signed in to protected routes." if is_in else "Signed out.",
            title="Session Auth",
            variant="success" if is_in else "info",
        )

    return pf.Page(
        pf.Column(
            pf.Card(
                pf.Row(
                    pf.Row(
                        pf.Heading("PyFront Console", level=2, test_id="app-title"),
                        pf.Badge(
                            lambda: f"Role: {ws.operator_name.value}",
                            variant="primary",
                            test_id="auth-badge",
                        ),
                        pf.Badge(
                            lambda: f"Layout mounts: {ws.layout_mount_count.value}",
                            variant="neutral",
                            test_id="layout-mount-badge",
                        ),
                        gap="sm",
                        align="center",
                    ),
                    pf.Row(
                        pf.Button(
                            lambda: "Sign Out" if ws.authenticated.value else "Sign In",
                            variant="secondary",
                            on_click=_toggle_auth,
                            test_id="toggle-auth-btn",
                        ),
                        pf.Button(
                            theme_label,
                            variant="ghost",
                            on_click=_toggle_theme,
                            test_id="theme-toggle-btn",
                        ),
                        gap="sm",
                    ),
                    justify="between",
                    align="center",
                ),
                padding="md",
            ),
            pf.Row(
                pf.Sidebar(
                    pf.Navigation(
                        pf.Link("Dashboard", to="/", exact=True, test_id="nav-dashboard"),
                        pf.Link("Users Directory", to="/users", test_id="nav-users"),
                        pf.Link("User #1 Profile", to="/users/1", test_id="nav-user-1"),
                        pf.Link("Settings (Guarded)", to="/settings", test_id="nav-settings"),
                    ),
                    title="Workspace",
                    test_id="main-sidebar",
                ),
                pf.Column(
                    pf.Outlet(),
                    gap="md",
                    style={"flex": "1", "min-width": "0"},
                ),
                gap="lg",
                align="start",
                class_name="pf-shell-layout",
            ),
            pf.ToastContainer(),
            gap="lg",
        )
    )
