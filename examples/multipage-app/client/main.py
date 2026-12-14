"""Client entrypoint for the PyFront Phase F multipage demo (runs in Pyodide)."""

from __future__ import annotations

from layout import AppLayout
from pages.dashboard import dashboard_page
from pages.settings import login_page, require_auth_guard, settings_page
from pages.user_detail import user_detail_page
from pages.users import users_page
from store import WORKSPACE_CTX, create_workspace_state

import pyfront as pf


def not_found_page(path: str) -> pf.VNode:
    return pf.Card(
        pf.Column(
            pf.Heading("404 — Route Not Found", level=1, test_id="not-found-heading"),
            pf.Text(f"No route matched {path!r}."),
            pf.Link("Return to Dashboard", to="/", test_id="not-found-home-link"),
            gap="md",
        )
    )


def _guarded_settings(match: pf.RouteMatch) -> str | bool:
    return require_auth_guard(match)


router = pf.Router(layout=AppLayout, not_found=not_found_page)
router.add_route("/", dashboard_page, name="dashboard")
router.add_route("/users", users_page, name="users")
router.add_route("/users/{user_id:int}", user_detail_page, name="user_detail")
router.add_route("/settings", settings_page, guards=(_guarded_settings,), name="settings")
router.add_route("/login", login_page, name="login")


def home() -> pf.VNode:
    ws = create_workspace_state()
    return pf.Provider(WORKSPACE_CTX, router(), value=ws)
