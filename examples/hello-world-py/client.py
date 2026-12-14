"""Browser-executed Python frontend for PyFront Phase D Hello World.

Everything in this file executes inside the Pyodide 314.0.8 Web Worker.
No SolidJS, React, or hand-written JavaScript is used.
"""

from __future__ import annotations

import sys

import pyfront as pf


def _make_multiplier(factor: int):
    # Demonstrates real Python closures running inside browser Pyodide.
    return lambda val: val * factor


def home():
    saved = pf.browser.storage.get("pf_py_count", "0")
    initial_count = int(saved) if saved and saved.lstrip("-").isdigit() else 0

    count = pf.state(initial_count, name="count")
    name = pf.state("", name="name")
    show_details = pf.state(False, name="show_details")
    is_loading_rpc = pf.state(False, name="is_loading_rpc")
    server_msg = pf.state("Click 'Ask Backend Python' to call @app.server.", name="server_msg")
    sync_msg = pf.state("Click 'Run Sync Backend' to test threaded RPC.", name="sync_msg")
    error_banner = pf.state("", name="error_banner")

    double_count = pf.computed(lambda: count.value * 2)
    triple_fn = _make_multiplier(3)
    triple_count = pf.computed(lambda: triple_fn(count.value))

    def _validate_name(val: str) -> str:
        clean = val.strip()
        if not clean:
            return "Name is required."
        if len(clean) < 3:
            return "Name must be at least 3 characters."
        return ""

    name_error = pf.computed(lambda: _validate_name(name.value))

    # Reactive Effect syncing counter changes to browser localStorage
    pf.effect(lambda: pf.browser.storage.set("pf_py_count", str(count.value)))

    def inc(_ev: pf.DOMEvent) -> None:
        count.value += 1

    def dec(_ev: pf.DOMEvent) -> None:
        count.value -= 1

    def reset(_ev: pf.DOMEvent) -> None:
        count.set(0)

    def on_name_input(ev: pf.DOMEvent) -> None:
        name.set(str(ev.value or ""))

    def toggle_details(_ev: pf.DOMEvent) -> None:
        show_details.toggle()

    def toggle_theme(_ev: pf.DOMEvent) -> None:
        pf.browser.document.toggle_theme()

    async def ask_server(_ev: pf.DOMEvent) -> None:
        err = _validate_name(name.value)
        if err:
            error_banner.set(f"Blocked locally in browser Python: {err}")
            return
        error_banner.set("")
        is_loading_rpc.set(True)
        try:
            res = await pf.rpc("greet", name=name.value.strip(), count=count.value)
            server_msg.set(
                f"{res['message']} (backend={res['backend_platform']}, pid={res['backend_pid']})"
            )
        except Exception as exc:
            error_banner.set(f"RPC failed: {exc}")
        finally:
            is_loading_rpc.set(False)

    async def run_sync(_ev: pf.DOMEvent) -> None:
        error_banner.set("")
        is_loading_rpc.set(True)
        try:
            res = await pf.rpc("sync_compute", name=name.value.strip() or "Developer")
            sync_msg.set(f"{res['message']} (thread={res['thread_name']})")
        except Exception as exc:
            error_banner.set(f"Sync RPC failed: {exc}")
        finally:
            is_loading_rpc.set(False)

    async def trigger_server_error(_ev: pf.DOMEvent) -> None:
        error_banner.set("")
        try:
            await pf.rpc("fail_demo")
        except pf.PyFrontServerError as exc:
            error_banner.set(f"Handled server error [{exc.code}]: {exc.message}")

    runtime_proof = f"{sys.implementation.name} {sys.version.split()[0]} ({sys.platform})"

    return pf.Page(
        pf.Container(
            pf.Column(
                pf.Row(
                    pf.Column(
                        pf.Heading("PyFront — Browser Python Runtime", level=1),
                        pf.Text(
                            "Frontend executing in: ",
                            runtime_proof,
                            as_="code",
                            size="sm",
                            test_id="runtime-proof",
                        ),
                        gap="xs",
                    ),
                    pf.Button(
                        "Toggle Theme",
                        variant="ghost",
                        on_click=toggle_theme,
                        test_id="toggle-theme-btn",
                    ),
                    justify="between",
                    align="center",
                ),
                pf.Card(
                    pf.Heading("1. Browser-Executed Python State (0 backend requests)", level=2),
                    pf.Text("Local counter: ", count, size="lg", test_id="counter-text"),
                    pf.Stack(
                        pf.Text(
                            lambda: f"Double (computed): {double_count.value}",
                            muted=True,
                            test_id="double-text",
                        ),
                        pf.Text(
                            lambda: f"Triple (closure): {triple_count.value}",
                            muted=True,
                            test_id="triple-text",
                        ),
                        direction="horizontal",
                        gap="lg",
                    ),
                    pf.Row(
                        pf.Button("Increment", on_click=inc, test_id="inc-btn"),
                        pf.Button(
                            "Decrement",
                            variant="secondary",
                            on_click=dec,
                            test_id="dec-btn",
                        ),
                        pf.Button("Reset", variant="ghost", on_click=reset, test_id="reset-btn"),
                        pf.Button(
                            "Toggle Details",
                            variant="secondary",
                            on_click=toggle_details,
                            test_id="toggle-details-btn",
                        ),
                    ),
                    pf.Show(
                        pf.Text(
                            "Conditional details rendered by Python inside Pyodide!",
                            muted=True,
                            test_id="details-panel",
                        ),
                        when=show_details,
                        fallback=pf.Text(
                            "Details hidden (Python Show fallback).",
                            muted=True,
                            size="sm",
                            test_id="details-fallback",
                        ),
                    ),
                    pf.Input(
                        label="Your Name",
                        placeholder="Enter at least 3 characters...",
                        value=name,
                        error=name_error,
                        on_input=on_name_input,
                        test_id="name-input",
                    ),
                    pf.Text(
                        lambda: f"Live preview: {name.value}",
                        size="sm",
                        muted=True,
                        test_id="name-preview",
                    ),
                ),
                pf.Card(
                    pf.Heading("2. Explicit Backend CPython RPC (@app.server)", level=2),
                    pf.Row(
                        pf.Button(
                            lambda: "Calling Server..."
                            if is_loading_rpc.value
                            else "Ask Backend Python",
                            disabled=is_loading_rpc,
                            on_click=ask_server,
                            test_id="ask-server-btn",
                        ),
                        pf.Button(
                            "Run Sync Backend",
                            variant="secondary",
                            disabled=is_loading_rpc,
                            on_click=run_sync,
                            test_id="sync-server-btn",
                        ),
                        pf.Button(
                            "Test Error Handling",
                            variant="danger",
                            on_click=trigger_server_error,
                            test_id="error-demo-btn",
                        ),
                    ),
                    pf.Text(server_msg, test_id="server-msg"),
                    pf.Text(sync_msg, muted=True, test_id="sync-msg"),
                    pf.Show(
                        pf.Text(error_banner, test_id="error-banner"),
                        when=lambda: bool(error_banner.value),
                    ),
                    variant="elevated",
                ),
                gap="lg",
            ),
            max_width="960px",
            padding="md",
        ),
        title="PyFront — Python-Native Demo",
    )
