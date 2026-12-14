"""Worker bootstrapper initializing PyFront Python runtime inside Pyodide MEMFS."""

from __future__ import annotations

import importlib
import json
import sys
import traceback
from typing import Any

from .browser import _TRANSPORT, browser
from .packages import _configure_runtime_meta
from .rpc import _DEFAULT_RPC
from .vdom import RuntimeRenderer

_RENDERER: RuntimeRenderer | None = None


def mount_app(
    *,
    module_name: str,
    entry_fn: str,
    config_json: str,
    emit_patch_cb: Any,
    api_call_cb: Any,
    api_call_binary_cb: Any = None,
) -> dict[str, Any]:
    """Mount the user's Python page inside the Pyodide Worker."""
    global _RENDERER
    cfg = json.loads(config_json)
    debug = bool(cfg.get("debug", False))

    def _emit_batch(ops: list[dict[str, Any]]) -> None:
        emit_patch_cb(json.dumps(ops))

    def _on_error(msg: str) -> None:
        emit_patch_cb(json.dumps([{"op": "runtime_error", "message": msg}]))

    def _on_structured_error(payload: dict[str, Any]) -> None:
        emit_patch_cb(json.dumps([payload]))

    def _send_api(req_id: str, ns: str, method: str, args: list[Any]) -> None:
        api_call_cb(json.dumps({"req_id": req_id, "ns": ns, "method": method, "args": args}))

    def _send_binary(
        req_id: str, ns: str, method: str, args: list[Any], raw: bytes
    ) -> None:
        if api_call_binary_cb is not None:
            api_call_binary_cb(req_id, ns, method, json.dumps(args), memoryview(raw))
        else:
            api_call_cb(
                json.dumps({"req_id": req_id, "ns": ns, "method": method, "args": args})
            )

    _TRANSPORT.configure(
        send_async=_send_api,
        send_binary=_send_binary,
        initial_path=str(cfg.get("path", "/")),
        initial_theme=str(cfg.get("theme", "light")),
        initial_storage=cfg.get("initial_storage") or {},
    )
    _DEFAULT_RPC.configure(str(cfg.get("rpc_ws_url", "")))
    _configure_runtime_meta(
        pyodide_version=str(cfg.get("pyodide_version", "314.0.8")),
        snapshot_hit=bool(cfg.get("snapshot_hit", False)),
        preloaded_packages=cfg.get("preloaded_packages") or (),
        timings=cfg.get("timings") or {},
    )

    _RENDERER = RuntimeRenderer(
        emit_batch=_emit_batch,
        on_error=_on_error,
        debug=debug,
        on_structured_error=_on_structured_error,
    )
    try:
        mod = importlib.import_module(module_name)
        page_fn = getattr(mod, entry_fn)
        root_vnode = page_fn()
        _RENDERER.mount(root_vnode)
    except Exception as exc:  # noqa: BLE001
        err_payload = _RENDERER._build_error_payload(exc, context="mount")
        if not debug:
            err_payload["traceback"] = ""
        else:
            err_payload["traceback"] = "".join(
                traceback.format_exception(type(exc), exc, exc.__traceback__)
            )
        _on_structured_error(err_payload)
        raise

    return get_runtime_info()


def mount_app_json(
    module_name: str,
    entry_fn: str,
    config_json: str,
    emit_patch_cb: Any,
    api_call_cb: Any,
    api_call_binary_cb: Any = None,
) -> str:
    return json.dumps(
        mount_app(
            module_name=module_name,
            entry_fn=entry_fn,
            config_json=config_json,
            emit_patch_cb=emit_patch_cb,
            api_call_cb=api_call_cb,
            api_call_binary_cb=api_call_binary_cb,
        )
    )


def get_runtime_info_json() -> str:
    return json.dumps(get_runtime_info())


def handle_dom_event(event_json: str) -> None:
    if _RENDERER is None:
        return
    payload = json.loads(event_json)
    handler_id = str(payload.get("handler_id", ""))
    _RENDERER.dispatch_event(handler_id, payload)


def handle_canvas_event(event_json: str) -> None:
    if _RENDERER is None:
        return
    payload = json.loads(event_json)
    node_id = str(payload.get("node_id", ""))
    _RENDERER.dispatch_canvas_event(node_id, payload.get("event") or {})


def handle_svg_event(event_json: str) -> None:
    if _RENDERER is None:
        return
    payload = json.loads(event_json)
    node_id = str(payload.get("node_id", ""))
    _RENDERER.dispatch_svg_event(node_id, payload.get("event") or {})


def handle_view3d_event(event_json: str) -> None:
    if _RENDERER is None:
        return
    payload = json.loads(event_json)
    node_id = str(payload.get("node_id", ""))
    _RENDERER.dispatch_view3d_event(node_id, payload.get("event") or {})


def handle_popstate(path: str) -> None:
    if _RENDERER is None:
        browser.location._sync_from_browser(path)
        return
    with _RENDERER._flush_guard():
        browser.location._sync_from_browser(path)


def handle_api_result(result_json: str) -> None:
    payload = json.loads(result_json)
    _TRANSPORT.resolve(
        str(payload.get("req_id", "")),
        value=payload.get("value"),
        error=payload.get("error"),
    )


def handle_api_binary_result(
    req_id: str, binary_proxy: Any, error: Any = None
) -> None:
    clean_err = str(error) if error else None
    raw: bytes | None = None
    try:
        if binary_proxy is not None and clean_err is None:
            raw = bytes(binary_proxy.to_py())
    finally:
        if binary_proxy is not None and hasattr(binary_proxy, "destroy"):
            binary_proxy.destroy()
    _TRANSPORT.resolve(str(req_id), value=raw, error=clean_err)


def handle_api_event(event_json: str) -> None:
    payload = json.loads(event_json)
    _TRANSPORT.emit_event(str(payload.get("sub_id", "")), payload.get("data"))


def get_runtime_info() -> dict[str, Any]:
    return {
        "implementation": sys.implementation.name,
        "python_version": sys.version.split()[0],
        "platform": sys.platform,
        "execution_mode": "browser_python_web_worker",
        "handler_count": _RENDERER.handler_count if _RENDERER else 0,
        "patch_batches_sent": _RENDERER.patch_batches_sent if _RENDERER else 0,
        "patch_ops_sent": _RENDERER.patch_ops_sent if _RENDERER else 0,
        "ws_sent_count": _DEFAULT_RPC.ws_sent_count,
        "ws_recv_count": _DEFAULT_RPC.ws_recv_count,
    }
