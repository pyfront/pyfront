"""Server-side CPython ASGI application for the PyFront Phase F multipage demo."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyfront as pf

_USERS_DB: list[dict[str, Any]] = [
    {
        "id": 1,
        "name": "Ada Lovelace",
        "email": "ada@pyfront.dev",
        "role": "Architect",
        "status": "active",
    },
    {
        "id": 2,
        "name": "Grace Hopper",
        "email": "grace@pyfront.dev",
        "role": "Compiler Lead",
        "status": "active",
    },
    {
        "id": 3,
        "name": "Guido van Rossum",
        "email": "guido@pyfront.dev",
        "role": "BDFL Emeritus",
        "status": "active",
    },
]

app = pf.App(
    title="PyFront Workspace Console",
    runtime="pyodide",
    client_file=Path(__file__).parent / "client" / "main.py",
    client_entry_fn="home",
    loading_title="PyFront Multipage Console",
    loading_message="Booting browser-side Python runtime (Pyodide 314.0.8)...",
)


@app.server("list_users")
async def list_users(session: pf.Session) -> dict[str, Any]:
    custom_users = session.data.get("custom_users", [])
    combined = [*_USERS_DB, *custom_users]
    return {"users": combined, "total": len(combined)}


@app.server("get_user")
async def get_user(user_id: int, session: pf.Session) -> dict[str, Any]:
    custom_users = session.data.get("custom_users", [])
    for record in [*_USERS_DB, *custom_users]:
        if int(record["id"]) == int(user_id):
            return {"user": record}
    raise ValueError(f"User #{user_id} was not found.")


@app.server("create_user")
async def create_user(
    name: str,
    email: str,
    role: str = "Member",
    *,
    session: pf.Session,
) -> dict[str, Any]:
    clean_name = name.strip()
    clean_email = email.strip()
    if len(clean_name) < 2:
        raise ValueError("Name must be at least 2 characters.")
    if "@" not in clean_email:
        raise ValueError("Valid email address is required.")
    custom_users = list(session.data.get("custom_users", []))
    next_id = max([int(u["id"]) for u in [*_USERS_DB, *custom_users]], default=0) + 1
    new_user = {
        "id": next_id,
        "name": clean_name,
        "email": clean_email,
        "role": role.strip() or "Member",
        "status": "active",
    }
    custom_users.append(new_user)
    session.data["custom_users"] = custom_users
    return {"user": new_user}


@app.server("save_settings")
async def save_settings(
    workspace_name: str,
    bio: str = "",
    compact_mode: bool = False,
    email_alerts: bool = True,
    *,
    session: pf.Session,
) -> dict[str, Any]:
    clean_name = workspace_name.strip()
    if not clean_name:
        raise ValueError("Workspace name cannot be empty.")
    saved = {
        "workspace_name": clean_name,
        "bio": bio.strip(),
        "compact_mode": bool(compact_mode),
        "email_alerts": bool(email_alerts),
    }
    session.data["settings"] = saved
    return {"saved": saved}


if __name__ == "__main__":
    app.run()
