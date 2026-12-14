"""PyFront Phase 1 runnable example: client-local reactivity + explicit server callbacks."""

from __future__ import annotations

import time

import pyfront.legacy as pf

app = pf.App(title="PyFront Phase 1 Legacy Demo", runtime="legacy")


@app.page("/")
def home() -> pf.Element:
    count = pf.signal(0, name="count")
    show_details = pf.signal(False, name="show_details")
    name = pf.signal("", name="name")
    server_msg = pf.signal(
        "Click 'Ask Python Server' to run an async Python callback.", name="server_msg"
    )
    sync_msg = pf.signal("Click 'Run Sync Python' to test threaded execution.", name="sync_msg")

    async def ask_server(ctx: pf.EventContext) -> None:
        who = str(ctx.signals.get("name", "")).strip() or "Developer"
        clicks = int(ctx.signals.get("count", 0))
        prev_calls = int(ctx.session.data.get("server_calls", 0)) + 1
        ctx.session.data["server_calls"] = prev_calls
        ctx.set_signal(
            server_msg,
            f"Hello {who}! Python recorded {clicks} local clicks (session calls: {prev_calls}).",
        )

    def run_sync_task(ctx: pf.EventContext) -> None:
        time.sleep(0.02)
        who = str(ctx.signals.get("name", "")).strip() or "Developer"
        ctx.set_signal(sync_msg, f"Threaded sync task completed for {who}!")

    return pf.Page(
        pf.Column(
            pf.Row(
                pf.Column(
                    pf.Heading("PyFront Phase 1", level=1),
                    pf.Text(
                        "Browser-owned reactivity with explicit Python server callbacks.",
                        muted=True,
                    ),
                    gap="xs",
                ),
                pf.Button(
                    "Toggle Theme",
                    variant="ghost",
                    on_click=pf.toggle_theme(),
                    test_id="toggle-theme-btn",
                ),
                justify="between",
                align="center",
            ),
            pf.Card(
                pf.Heading("1. Browser-Local State (0 server round trips)", level=2),
                pf.Text("Local counter: ", count, size="lg", test_id="counter-text"),
                pf.Row(
                    pf.Button(
                        "Increment",
                        on_click=count.set(count + 1),
                        test_id="inc-btn",
                    ),
                    pf.Button(
                        "Decrement",
                        variant="secondary",
                        on_click=count.set(count - 1),
                        test_id="dec-btn",
                    ),
                    pf.Button(
                        "Reset",
                        variant="ghost",
                        on_click=count.set(0),
                        test_id="reset-btn",
                    ),
                    pf.Button(
                        "Toggle Details",
                        variant="secondary",
                        on_click=show_details.toggle(),
                        test_id="toggle-details-btn",
                    ),
                ),
                pf.Show(
                    pf.Text(
                        "Conditional details rendered purely in the browser via SolidJS.",
                        muted=True,
                        test_id="details-panel",
                    ),
                    when=show_details,
                    fallback=pf.Text(
                        "Details hidden (client fallback).",
                        muted=True,
                        size="sm",
                        test_id="details-fallback",
                    ),
                ),
                pf.Input(
                    label="Your Name",
                    placeholder="Type your name...",
                    value=name,
                    on_input=name.bind(),
                    test_id="name-input",
                ),
                pf.Text("Live preview: ", name, size="sm", muted=True, test_id="name-preview"),
            ),
            pf.Card(
                pf.Heading("2. Explicit Python Server Callbacks", level=2),
                pf.Row(
                    pf.Button(
                        "Ask Python Server",
                        on_click=pf.server_action(ask_server, read=[name, count]),
                        test_id="ask-server-btn",
                    ),
                    pf.Button(
                        "Run Sync Python",
                        variant="secondary",
                        on_click=pf.server_action(run_sync_task, read=[name]),
                        test_id="sync-server-btn",
                    ),
                ),
                pf.Text(server_msg, test_id="server-msg"),
                pf.Text(sync_msg, muted=True, test_id="sync-msg"),
                variant="elevated",
            ),
            gap="lg",
        ),
        title="PyFront Phase 1 Demo",
    )


if __name__ == "__main__":
    app.run()
