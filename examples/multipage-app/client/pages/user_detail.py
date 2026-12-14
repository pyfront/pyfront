"""Dynamic parameterized route page (`/users/{user_id:int}`)."""

from __future__ import annotations

import pyfront as pf


def user_detail_page(user_id: int) -> pf.VNode:
    search = pf.use_search_params()
    source = search.get("source", "direct")
    user_query = pf.use_query(
        f"user:{user_id}",
        lambda: pf.rpc("get_user", user_id=user_id),
        ttl_seconds=60.0,
    )

    def _user_field(key: str) -> str:
        rec = (user_query.data.value or {}).get("user", {})
        return str(rec.get(key, "..."))

    return pf.Transition(
        pf.Column(
            pf.Row(
                pf.Link("<- Back to Users", to="/users", test_id="back-to-users"),
                pf.Badge(
                    f"Route param user_id={user_id}",
                    variant="primary",
                    test_id="param-badge",
                ),
                pf.Badge(f"query source={source}", variant="neutral", test_id="query-badge"),
                gap="sm",
                align="center",
            ),
            pf.Show(
                pf.Card(
                    pf.Column(
                        pf.Heading(
                            lambda: _user_field("name") or f"User #{user_id}",
                            level=1,
                            test_id="detail-user-name",
                        ),
                        pf.Text(
                            lambda: f"Email: {_user_field('email')}",
                            test_id="detail-user-email",
                        ),
                        pf.Text(
                            lambda: f"Role: {_user_field('role')}",
                            muted=True,
                            test_id="detail-user-role",
                        ),
                        gap="sm",
                    )
                ),
                when=lambda: not user_query.error.value,
                fallback=pf.Alert(
                    user_query.error,
                    title="Lookup Failed",
                    variant="danger",
                    test_id="detail-error",
                ),
            ),
            gap="md",
        ),
        preset="fade",
    )
