"""Protected Settings page and Sign-In route demonstrating route guards and form controls."""

from __future__ import annotations

from urllib.parse import quote

from store import WORKSPACE_CTX

import pyfront as pf


def require_auth_guard(match: pf.RouteMatch) -> str | bool:
    ws = pf.use_context(WORKSPACE_CTX)
    if ws.authenticated.peek():
        return True
    return f"/login?next={quote(match.path, safe='/')}"


def settings_page() -> pf.VNode:
    settings_form = pf.FormState(
        {
            "workspace_name": ("PyFront Engineering", [pf.required(), pf.min_length(3)]),
            "bio": ("Python runs UI state in WebAssembly.", []),
            "compact_mode": (False, []),
            "email_alerts": (True, []),
        }
    )
    saved_banner = pf.state("", name="settings_saved_banner")

    async def _on_submit(_ev: pf.DOMEvent | None = None) -> None:
        async def _save(vals: dict[str, object]) -> None:
            res = await pf.rpc(
                "save_settings",
                workspace_name=vals["workspace_name"],
                bio=vals["bio"],
                compact_mode=vals["compact_mode"],
                email_alerts=vals["email_alerts"],
            )
            saved_banner.set(f"Saved settings for {res['saved']['workspace_name']}!")
            pf.push_toast("Workspace settings persisted on CPython.", variant="success")

        await settings_form.submit(_save)

    return pf.Transition(
        pf.Column(
            pf.Heading("Workspace Settings", level=1, test_id="page-heading"),
            pf.Card(
                pf.Form(
                    pf.Input(
                        label="Workspace Name",
                        value=settings_form.field("workspace_name").value_state,
                        error=settings_form.field("workspace_name").error_state,
                        on_input=lambda ev: settings_form.field("workspace_name").set_value(
                            ev.value or ""
                        ),
                        test_id="settings-name-input",
                    ),
                    pf.Textarea(
                        label="Workspace Description",
                        value=settings_form.field("bio").value_state,
                        on_input=lambda ev: settings_form.field("bio").set_value(ev.value or ""),
                        test_id="settings-bio-input",
                    ),
                    pf.Row(
                        pf.Switch(
                            "Compact Table Mode",
                            checked=settings_form.field("compact_mode").value_state,
                            test_id="settings-compact-switch",
                        ),
                        pf.Checkbox(
                            "Enable Email Alerts",
                            checked=settings_form.field("email_alerts").value_state,
                            on_change=lambda ev: settings_form.field("email_alerts").set_value(
                                bool(ev.value), validate_now=False
                            ),
                            test_id="settings-alerts-checkbox",
                        ),
                        gap="lg",
                    ),
                    pf.Show(
                        pf.Alert(saved_banner, variant="success", test_id="settings-saved-alert"),
                        when=lambda: bool(saved_banner.value),
                    ),
                    pf.Button(
                        "Save Settings",
                        type="submit",
                        disabled=settings_form.submitting,
                        test_id="save-settings-btn",
                    ),
                    on_submit=_on_submit,
                )
            ),
            gap="md",
        )
    )


def login_page() -> pf.VNode:
    ws = pf.use_context(WORKSPACE_CTX)
    query = pf.use_search_params()
    next_path = query.get("next", "/settings")

    def _sign_in() -> None:
        ws.authenticated.set(True)
        ws.operator_name.set("Admin")
        pf.navigate(next_path, replace=True)

    return pf.Card(
        pf.Column(
            pf.Heading("Authentication Required", level=1, test_id="login-heading"),
            pf.Text(
                f"Route guard redirected you here before accessing {next_path}.",
                muted=True,
                test_id="login-reason",
            ),
            pf.Button(
                "Sign In as Demo Admin",
                variant="primary",
                on_click=_sign_in,
                test_id="login-submit-btn",
            ),
            gap="md",
        )
    )
