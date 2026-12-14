"""Users directory page demonstrating cached use_query, Table, Modal, and Form validation."""

from __future__ import annotations

import pyfront as pf


def users_page() -> pf.VNode:
    users_query = pf.use_query("users:all", lambda: pf.rpc("list_users"), ttl_seconds=60.0)
    modal_open = pf.state(False, name="create_user_modal")

    user_form = pf.FormState(
        {
            "name": ("", [pf.required("Full name is required."), pf.min_length(2)]),
            "email": ("", [pf.required("Email is required."), pf.email_validator()]),
            "role": ("Engineer", [pf.required()]),
        }
    )

    async def _submit_new_user(_ev: pf.DOMEvent | None = None) -> None:
        async def _send(values: dict[str, str]) -> None:
            await pf.rpc(
                "create_user",
                name=values["name"],
                email=values["email"],
                role=values["role"],
            )
            pf.invalidate_query("users:all")
            await users_query.refetch(bypass_cache=True)
            modal_open.set(False)
            user_form.reset()
            pf.push_toast(f"Created user {values['name']}.", variant="success")

        await user_form.submit(_send)

    async def _refresh_now() -> None:
        pf.invalidate_query("users:all")
        await users_query.refetch(bypass_cache=True)
        pf.push_toast("Users reloaded from CPython backend.", variant="info")

    return pf.Transition(
        pf.Column(
            pf.Row(
                pf.Column(
                    pf.Heading("Users Directory", level=1, test_id="page-heading"),
                    pf.Row(
                        pf.Badge(
                            lambda: (
                                "Cached (use_query)"
                                if users_query.from_cache.value
                                else "Fetched from Server"
                            ),
                            variant="primary",
                            test_id="users-cache-badge",
                        ),
                        pf.Show(pf.Spinner(size="sm"), when=users_query.loading),
                        gap="sm",
                    ),
                    gap="xs",
                ),
                pf.Row(
                    pf.Button(
                        "Refresh",
                        variant="secondary",
                        on_click=_refresh_now,
                        test_id="refresh-users-btn",
                    ),
                    pf.Button(
                        "New User",
                        variant="primary",
                        on_click=lambda: modal_open.set(True),
                        test_id="open-new-user-modal",
                    ),
                    gap="sm",
                ),
                justify="between",
                align="center",
            ),
            pf.Show(
                pf.Alert(users_query.error, title="Query Error", variant="danger"),
                when=lambda: bool(users_query.error.value),
            ),
            pf.Table(
                [("id", "ID"), ("name", "Name"), ("email", "Email"), ("role", "Role")],
                rows=lambda: (users_query.data.value or {}).get("users", []),
                on_row_click=lambda rec: pf.navigate(f"/users/{rec['id']}?source=table"),
                test_id="users-table",
            ),
            pf.Modal(
                pf.Form(
                    pf.Input(
                        label="Full Name",
                        placeholder="Katherine Johnson",
                        value=user_form.field("name").value_state,
                        error=user_form.field("name").error_state,
                        on_input=lambda ev: user_form.field("name").set_value(ev.value or ""),
                        test_id="new-user-name",
                    ),
                    pf.Input(
                        label="Email Address",
                        type="email",
                        placeholder="kjohnson@pyfront.dev",
                        value=user_form.field("email").value_state,
                        error=user_form.field("email").error_state,
                        on_input=lambda ev: user_form.field("email").set_value(ev.value or ""),
                        test_id="new-user-email",
                    ),
                    pf.Select(
                        [("Engineer", "Engineer"), ("Architect", "Architect"), ("Admin", "Admin")],
                        label="Role",
                        value=user_form.field("role").value_state,
                        on_change=lambda ev: user_form.field("role").set_value(
                            ev.value or "Engineer"
                        ),
                        test_id="new-user-role",
                    ),
                    pf.Show(
                        pf.Alert(user_form.form_error, variant="danger"),
                        when=lambda: bool(user_form.form_error.value),
                    ),
                    pf.Row(
                        pf.Button(
                            "Cancel",
                            variant="ghost",
                            on_click=lambda: modal_open.set(False),
                            test_id="cancel-new-user",
                        ),
                        pf.Button(
                            "Create User",
                            type="submit",
                            disabled=user_form.submitting,
                            test_id="submit-new-user",
                        ),
                        justify="end",
                        gap="sm",
                    ),
                    on_submit=_submit_new_user,
                    test_id="new-user-form",
                ),
                open=modal_open,
                title="Create Workspace User",
                on_close=lambda: modal_open.set(False),
                test_id="new-user-modal",
            ),
            gap="lg",
        ),
        preset="slide-up",
    )
