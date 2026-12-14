"""Python-owned reactive tree renderer emitting targeted DOM patches."""

from __future__ import annotations

import traceback
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from .components import VNode
from .reactive import (
    Computed,
    Effect,
    Scope,
    State,
    batch,
    flush_mount_callbacks,
    use_scope,
)

_CO_COROUTINE = 0x80
_CO_ITERABLE_COROUTINE = 0x100
_MOUNTED_VNODE_IDS: dict[int, str] = {}


def get_mounted_node_id(target: Any) -> str | None:
    """Resolve the DOM node ID for a mounted VNode if tracked."""
    return _MOUNTED_VNODE_IDS.get(id(target))


@dataclass(frozen=True, slots=True)
class DOMEvent:
    """Browser DOM event forwarded from the JS bridge into Python handlers."""

    name: str
    target_id: str
    value: Any = None
    key: str | None = None
    files: list[dict[str, Any]] | None = None


def _is_reactive(val: Any) -> bool:
    return isinstance(val, (State, Computed)) or callable(val)


def _eval_reactive(val: Any) -> Any:
    if isinstance(val, (State, Computed)):
        return val.value
    if callable(val):
        return val()
    return val


def _call_item_fn(fn: Callable[..., Any], item: Any, idx: int) -> Any:
    code = getattr(fn, "__code__", None)
    if code is not None:
        argcount = code.co_argcount
        if hasattr(fn, "__self__") and getattr(fn, "__self__", None) is not None:
            argcount = max(0, argcount - 1)
        defaults = getattr(fn, "__defaults__", None) or ()
        required_args = max(0, argcount - len(defaults))
        if required_args <= 1:
            return fn(item)
        return fn(item, idx)
    import inspect

    params = inspect.signature(fn).parameters
    if len(params) <= 1:
        return fn(item)
    return fn(item, idx)


class RuntimeRenderer:
    """Mounts Python VNodes and emits batched targeted patches on state updates."""

    def __init__(
        self,
        emit_batch: Callable[[list[dict[str, Any]]], None],
        on_error: Callable[[str], None] | None = None,
        *,
        debug: bool = False,
        on_structured_error: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self._emit_batch = emit_batch
        self._on_error = on_error
        self._debug = debug
        self._on_structured_error = on_structured_error
        self._root_scope: Scope | None = None
        self._handlers: dict[
            str, tuple[Callable[..., Any], Callable[[Exception], None] | None]
        ] = {}
        self._error_boundaries: list[Callable[[Exception], None]] = []
        self._handler_seq = 0
        self._canvas_targets: dict[str, Any] = {}
        self._svg_targets: dict[str, Any] = {}
        self._view3d_targets: dict[str, Any] = {}
        self._queued_ops: list[dict[str, Any]] = []
        self._flush_depth = 0
        self.patch_batches_sent = 0
        self.patch_ops_sent = 0

    @property
    def handler_count(self) -> int:
        return len(self._handlers)

    @contextmanager
    def _flush_guard(self):
        self._flush_depth += 1
        try:
            with batch():
                yield
        finally:
            self._flush_depth -= 1
            if self._flush_depth == 0:
                self._flush()

    def _queue(self, op: dict[str, Any]) -> None:
        self._queued_ops.append(op)
        if self._flush_depth == 0:
            self._flush()

    def _flush(self) -> None:
        if self._queued_ops:
            ops = list(self._queued_ops)
            self._queued_ops.clear()
            self.patch_batches_sent += 1
            self.patch_ops_sent += len(ops)
            self._emit_batch(ops)
        flush_mount_callbacks(self._root_scope)

    def _register_handler(self, fn: Callable[..., Any], scope: Scope) -> str:
        self._handler_seq += 1
        hid = f"pyh_{self._handler_seq}"
        catcher = self._error_boundaries[-1] if self._error_boundaries else None
        self._handlers[hid] = (fn, catcher)

        def _cleanup() -> None:
            self._handlers.pop(hid, None)

        scope.on_cleanup(_cleanup)
        return hid

    def _mount_node(self, node: VNode, path_id: str, scope: Scope) -> dict[str, Any]:
        node_id = node.key or path_id
        vid = id(node)
        _MOUNTED_VNODE_IDS[vid] = node_id
        def _drop_mounted_id(_vid: int = vid) -> None:
            _MOUNTED_VNODE_IDS.pop(_vid, None)

        scope.on_cleanup(_drop_mounted_id)

        if node.type == "Show":
            return self._mount_show(node, node_id, scope)
        if node.type == "Provider":
            return self._mount_provider(node, node_id, scope)
        if node.type == "ErrorBoundary":
            return self._mount_error_boundary(node, node_id, scope)
        if node.type == "Dynamic":
            return self._mount_dynamic(node, node_id, scope)
        if node.type == "For":
            return self._mount_for(node, node_id, scope)
        if node.type == "Canvas":
            return self._mount_canvas(node, node_id, scope)
        if node.type == "SVG":
            return self._mount_svg(node, node_id, scope)
        if node.type == "View3D":
            return self._mount_view3d(node, node_id, scope)

        props_out: dict[str, Any] = {}
        for k, raw_val in node.props.items():
            if _is_reactive(raw_val):
                first = True
                initial_val: Any = None

                def _bind_prop(prop_name: str = k, src: Any = raw_val) -> None:
                    nonlocal first, initial_val
                    val = _eval_reactive(src)
                    if first:
                        first = False
                        initial_val = val
                    else:
                        self._queue(
                            {"op": "set_prop", "node_id": node_id, "prop": prop_name, "value": val}
                        )

                with use_scope(scope):
                    Effect(_bind_prop)
                props_out[k] = initial_val
            else:
                props_out[k] = raw_val

        events_out: dict[str, str] = {}
        for ev_name, fn in node.events.items():
            events_out[ev_name] = self._register_handler(fn, scope)

        children_out: list[Any] = []
        for idx, child in enumerate(node.children):
            children_out.append(self._mount_child(child, f"{node_id}.{idx}", scope))

        out: dict[str, Any] = {
            "id": node_id,
            "type": node.type,
            "props": props_out,
            "events": events_out,
            "children": children_out,
        }
        return out

    def _mount_canvas(self, node: VNode, node_id: str, scope: Scope) -> dict[str, Any]:
        canvas_obj = node.props["_canvas"]
        self._canvas_targets[node_id] = canvas_obj

        def _drop_canvas() -> None:
            self._canvas_targets.pop(node_id, None)

        scope.on_cleanup(_drop_canvas)

        def _emit_canvas_render(scene_payload: dict[str, Any]) -> None:
            self._queue({"op": "canvas_render", "node_id": node_id, "scene": scene_payload})

        initial_scene = canvas_obj._bind_reactive_to_scope(node_id, scope, _emit_canvas_render)
        props_out: dict[str, Any] = {"scene": initial_scene}
        for k in ("class_name", "style", "test_id"):
            if k in node.props:
                props_out[k] = node.props[k]
        return {
            "id": node_id,
            "type": "Canvas",
            "props": props_out,
            "events": {},
            "children": [],
        }

    def _mount_svg(self, node: VNode, node_id: str, scope: Scope) -> dict[str, Any]:
        svg_obj = node.props.get("_svg")
        if svg_obj is None:
            return {
                "id": node_id,
                "type": "SVG",
                "props": {"tree": None},
                "events": {},
                "children": [],
            }
        self._svg_targets[node_id] = svg_obj
        scope.on_cleanup(lambda nid=node_id: self._svg_targets.pop(nid, None))

        def _emit_svg_patch(op: dict[str, Any]) -> None:
            self._queue(op)

        initial_tree = svg_obj._bind_reactive_to_scope(node_id, scope, _emit_svg_patch)
        props_out: dict[str, Any] = {"tree": initial_tree}
        for k in ("class_name", "style", "test_id"):
            if k in node.props:
                props_out[k] = node.props[k]
        return {
            "id": node_id,
            "type": "SVG",
            "props": props_out,
            "events": {},
            "children": [],
        }

    def _mount_view3d(self, node: VNode, node_id: str, scope: Scope) -> dict[str, Any]:
        view_obj = node.props.get("_view3d")
        if view_obj is None:
            return {
                "id": node_id,
                "type": "View3D",
                "props": {"spec": None},
                "events": {},
                "children": [],
            }
        self._view3d_targets[node_id] = view_obj
        scope.on_cleanup(lambda nid=node_id: self._view3d_targets.pop(nid, None))

        def _emit_view3d_ops(ops: list[dict[str, Any]]) -> None:
            self._queue({"op": "view3d_ops", "view_id": node_id, "ops": ops})

        initial_spec = view_obj._bind_reactive_to_scope(node_id, scope, _emit_view3d_ops)
        props_out: dict[str, Any] = {"spec": initial_spec}
        for k in ("class_name", "style", "test_id"):
            if k in node.props:
                props_out[k] = node.props[k]
        return {
            "id": node_id,
            "type": "View3D",
            "props": props_out,
            "events": {},
            "children": [],
        }

    def _mount_child(self, child: Any, child_id: str, scope: Scope) -> Any:
        if not isinstance(child, VNode) and hasattr(child, "to_vnode"):
            child = child.to_vnode()
        if isinstance(child, VNode):
            return self._mount_node(child, child_id, scope)
        if _is_reactive(child):
            txt_id = f"{child_id}:txt"
            first = True
            initial_txt = ""

            def _bind_text(src: Any = child, tid: str = txt_id) -> None:
                nonlocal first, initial_txt
                val = _eval_reactive(src)
                txt = "" if val is None else str(val)
                if first:
                    first = False
                    initial_txt = txt
                else:
                    self._queue({"op": "set_text", "node_id": tid, "value": txt})

            with use_scope(scope):
                Effect(_bind_text)
            return {
                "id": txt_id,
                "type": "TextNode",
                "props": {"text": initial_txt},
                "events": {},
                "children": [],
            }
        return "" if child is None else str(child)

    def _mount_show(self, node: VNode, node_id: str, parent_scope: Scope) -> dict[str, Any]:
        when_src = node.props.get("when", False)
        branch_scope: Scope | None = None
        last_truthy: bool | None = None
        initial_children: list[Any] = []

        def _build_branch(truthy: bool) -> list[Any]:
            nonlocal branch_scope
            if branch_scope is not None:
                branch_scope.dispose()
            branch_scope = parent_scope.create_child()
            active_items: list[Any] = []
            with use_scope(branch_scope):
                if truthy:
                    for idx, ch in enumerate(node.children):
                        active_items.append(
                            self._mount_child(ch, f"{node_id}.t.{idx}", branch_scope)
                        )
                else:
                    fb = node.slots.get("fallback")
                    if fb is not None:
                        active_items.append(self._mount_child(fb, f"{node_id}.f", branch_scope))
            return active_items

        def _watch_show() -> None:
            nonlocal last_truthy, initial_children
            truthy = bool(_eval_reactive(when_src))
            if last_truthy is None:
                last_truthy = truthy
                initial_children = _build_branch(truthy)
            elif truthy != last_truthy:
                last_truthy = truthy
                next_children = _build_branch(truthy)
                self._queue(
                    {
                        "op": "replace_node",
                        "node_id": node_id,
                        "node": {
                            "id": node_id,
                            "type": "Show",
                            "props": {},
                            "events": {},
                            "children": next_children,
                        },
                    }
                )

        with use_scope(parent_scope):
            Effect(_watch_show)

        return {
            "id": node_id,
            "type": "Show",
            "props": {},
            "events": {},
            "children": initial_children,
        }

    def _mount_provider(self, node: VNode, node_id: str, scope: Scope) -> dict[str, Any]:
        ctx = node.props["_ctx"]
        val = node.props["_value"]
        prov_scope = scope.create_child()
        prov_scope.provide_context(id(ctx), val)
        children_out: list[Any] = []
        with use_scope(prov_scope), ctx.provide(val):
            for idx, ch in enumerate(node.children):
                children_out.append(self._mount_child(ch, f"{node_id}.{idx}", prov_scope))
        return {
            "id": node_id,
            "type": "Provider",
            "props": {},
            "events": {},
            "children": children_out,
        }

    def _mount_dynamic(self, node: VNode, node_id: str, parent_scope: Scope) -> dict[str, Any]:
        render_fn = node.props["render"]
        key_fn = node.props.get("key_fn")
        boundary_catcher = self._error_boundaries[-1] if self._error_boundaries else None
        branch_scope: Scope | None = None
        last_key: Any = object()
        initialized = False
        initial_children: list[Any] = []

        def _render_into_branch() -> list[Any]:
            nonlocal branch_scope
            if branch_scope is not None:
                branch_scope.dispose()
            branch_scope = parent_scope.create_child()
            with use_scope(branch_scope):
                result = render_fn()
                return [self._mount_child(result, f"{node_id}.d", branch_scope)]

        def _watch_dynamic() -> None:
            nonlocal last_key, initialized, initial_children
            if not initialized:
                initialized = True
                if key_fn is not None:
                    last_key = key_fn()
                initial_children = _render_into_branch()
                return
            if key_fn is not None:
                new_key = key_fn()
                if new_key == last_key:
                    return
                last_key = new_key
            try:
                next_children = _render_into_branch()
            except Exception as exc:  # noqa: BLE001
                if boundary_catcher is not None:
                    boundary_catcher(exc)
                    return
                raise
            self._queue(
                {
                    "op": "replace_node",
                    "node_id": node_id,
                    "node": {
                        "id": node_id,
                        "type": "Dynamic",
                        "props": {},
                        "events": {},
                        "children": next_children,
                    },
                }
            )

        with use_scope(parent_scope):
            Effect(_watch_dynamic)

        return {
            "id": node_id,
            "type": "Dynamic",
            "props": {},
            "events": {},
            "children": initial_children,
        }

    def _mount_error_boundary(
        self,
        node: VNode,
        node_id: str,
        parent_scope: Scope,
    ) -> dict[str, Any]:
        fallback_spec = node.props.get("fallback")
        active_scope: Scope | None = None
        fallback_seq = 0

        def _render_fallback(exc: Exception) -> list[Any]:
            nonlocal active_scope, fallback_seq
            if active_scope is not None:
                active_scope.dispose()
            active_scope = parent_scope.create_child()
            fallback_seq += 1

            def _reset() -> None:
                children = _try_mount_children(is_reset=True)
                self._queue(
                    {
                        "op": "replace_node",
                        "node_id": node_id,
                        "node": {
                            "id": node_id,
                            "type": "ErrorBoundary",
                            "props": {},
                            "events": {},
                            "children": children,
                        },
                    }
                )

            with use_scope(active_scope):
                fb_node = (
                    fallback_spec(exc, _reset)
                    if callable(fallback_spec)
                    else fallback_spec
                )
                if fb_node is None:
                    return []
                return [self._mount_child(fb_node, f"{node_id}.fb.{fallback_seq}", active_scope)]

        def _catch_runtime(exc: Exception) -> None:
            fb_children = _render_fallback(exc)
            self._queue(
                {
                    "op": "replace_node",
                    "node_id": node_id,
                    "node": {
                        "id": node_id,
                        "type": "ErrorBoundary",
                        "props": {},
                        "events": {},
                        "children": fb_children,
                    },
                }
            )

        def _try_mount_children(*, is_reset: bool = False) -> list[Any]:
            nonlocal active_scope
            if active_scope is not None:
                active_scope.dispose()
            active_scope = parent_scope.create_child()
            self._error_boundaries.append(_catch_runtime)
            try:
                mounted: list[Any] = []
                suffix = ".r" if is_reset else ""
                with use_scope(active_scope):
                    for idx, ch in enumerate(node.children):
                        mounted.append(
                            self._mount_child(ch, f"{node_id}{suffix}.{idx}", active_scope)
                        )
                return mounted
            except Exception as exc:  # noqa: BLE001
                return _render_fallback(exc)
            finally:
                self._error_boundaries.pop()

        initial_children = _try_mount_children()
        return {
            "id": node_id,
            "type": "ErrorBoundary",
            "props": {},
            "events": {},
            "children": initial_children,
        }

    def _mount_for(self, node: VNode, node_id: str, parent_scope: Scope) -> dict[str, Any]:
        each_src = node.props.get("each", ())
        render_item = node.props["render"]
        key_fn = node.props.get("key_fn")
        fallback_node = node.slots.get("fallback")

        mounted_items: list[tuple[str, Scope, str]] = []
        fallback_scope: Scope | None = None
        first = True
        initial_children: list[Any] = []
        render_seq = 0

        def _props_static() -> dict[str, Any]:
            out: dict[str, Any] = {}
            for k in ("class_name", "style", "test_id"):
                if k in node.props:
                    out[k] = node.props[k]
            return out

        def _mount_all_items(items: list[Any], keys: list[str]) -> list[Any]:
            nonlocal mounted_items, render_seq
            render_seq += 1
            for _, sc, _ in mounted_items:
                sc.dispose()
            mounted_items = []
            out: list[Any] = []
            for idx, (item_key, item) in enumerate(zip(keys, items, strict=True)):
                item_scope = parent_scope.create_child()
                with use_scope(item_scope):
                    built = _call_item_fn(render_item, item, idx)
                    path = f"{node_id}.k.{item_key}.{render_seq}"
                    ser = self._mount_child(built, path, item_scope)
                dom_id = ser["id"] if isinstance(ser, dict) else path
                mounted_items.append((item_key, item_scope, dom_id))
                out.append(ser)
            return out

        def _reconcile() -> None:
            nonlocal first, initial_children, fallback_scope, mounted_items, render_seq
            raw_items = list(_eval_reactive(each_src) or ())
            seen_keys: dict[str, int] = {}
            new_keys: list[str] = []
            for idx, item in enumerate(raw_items):
                base_k = str(_call_item_fn(key_fn, item, idx)) if key_fn is not None else str(idx)
                count = seen_keys.get(base_k, 0)
                seen_keys[base_k] = count + 1
                unique_k = base_k if count == 0 else f"{base_k}#{count}"
                new_keys.append(unique_k)

            if first:
                first = False
                if not raw_items and fallback_node is not None:
                    fallback_scope = parent_scope.create_child()
                    initial_children = [
                        self._mount_child(fallback_node, f"{node_id}.fb", fallback_scope)
                    ]
                else:
                    initial_children = _mount_all_items(raw_items, new_keys)
                return

            # Transitions involving empty <-> fallback trigger clean subtree replacement.
            if (not mounted_items and fallback_scope is not None) or (not raw_items):
                if fallback_scope is not None:
                    fallback_scope.dispose()
                    fallback_scope = None
                if not raw_items and fallback_node is not None:
                    for _, sc, _ in mounted_items:
                        sc.dispose()
                    mounted_items = []
                    fallback_scope = parent_scope.create_child()
                    next_children = [
                        self._mount_child(fallback_node, f"{node_id}.fb", fallback_scope)
                    ]
                else:
                    next_children = _mount_all_items(raw_items, new_keys)
                self._queue(
                    {
                        "op": "replace_node",
                        "node_id": node_id,
                        "node": {
                            "id": node_id,
                            "type": "For",
                            "props": _props_static(),
                            "events": {},
                            "children": next_children,
                        },
                    }
                )
                return

            old_by_key = {k: (sc, did) for k, sc, did in mounted_items}
            new_key_set = set(new_keys)
            surviving_old = [k for k, _, _ in mounted_items if k in new_key_set]
            surviving_new = [k for k in new_keys if k in old_by_key]

            # If existing surviving keys maintain relative order, emit surgical patches.
            if surviving_old == surviving_new:
                kept: list[tuple[str, Scope, str]] = []
                for old_k, old_sc, old_dom_id in mounted_items:
                    if old_k not in new_key_set:
                        old_sc.dispose()
                        self._queue({"op": "remove_child", "node_id": old_dom_id})
                    else:
                        kept.append((old_k, old_sc, old_dom_id))

                next_mounted: list[tuple[str, Scope, str]] = []
                render_seq += 1
                kept_map = {k: (sc, did) for k, sc, did in kept}
                for idx, (item_key, item) in enumerate(zip(new_keys, raw_items, strict=True)):
                    if item_key in kept_map:
                        sc, dom_id = kept_map[item_key]
                        next_mounted.append((item_key, sc, dom_id))
                    else:
                        item_scope = parent_scope.create_child()
                        with use_scope(item_scope):
                            built = _call_item_fn(render_item, item, idx)
                            path = f"{node_id}.k.{item_key}.{render_seq}"
                            ser = self._mount_child(built, path, item_scope)
                        dom_id = ser["id"] if isinstance(ser, dict) else path
                        next_mounted.append((item_key, item_scope, dom_id))
                        self._queue(
                            {
                                "op": "insert_child",
                                "parent_id": node_id,
                                "index": idx,
                                "node": ser,
                            }
                        )
                mounted_items = next_mounted
            else:
                next_children = _mount_all_items(raw_items, new_keys)
                self._queue(
                    {
                        "op": "replace_node",
                        "node_id": node_id,
                        "node": {
                            "id": node_id,
                            "type": "For",
                            "props": _props_static(),
                            "events": {},
                            "children": next_children,
                        },
                    }
                )

        with use_scope(parent_scope):
            Effect(_reconcile)

        return {
            "id": node_id,
            "type": "For",
            "props": _props_static(),
            "events": {},
            "children": initial_children,
        }

    def mount(self, root: VNode) -> dict[str, Any]:
        """Mount a Python root VNode and emit the initial mount patch."""
        self.dispose()
        self._root_scope = Scope()
        serialized = self._mount_node(root, "pf-0", self._root_scope)
        self._emit_batch([{"op": "mount", "root": serialized}])
        self.patch_batches_sent += 1
        self.patch_ops_sent += 1
        flush_mount_callbacks(self._root_scope)
        return serialized

    def dispatch_event(self, handler_id: str, event_data: dict[str, Any]) -> None:
        """Invoke a Python event handler inside a batched patch flush."""
        entry = self._handlers.get(handler_id)
        if entry is None:
            return
        fn, boundary_catcher = entry
        ev = DOMEvent(
            name=str(event_data.get("name", "event")),
            target_id=str(event_data.get("target_id", "")),
            value=event_data.get("value"),
            key=event_data.get("key"),
            files=event_data.get("files"),
        )
        try:
            with self._flush_guard():
                code = getattr(fn, "__code__", None)
                if code is not None:
                    argcount = code.co_argcount
                    # Account for bound `self` / `cls`
                    if hasattr(fn, "__self__") and getattr(fn, "__self__", None) is not None:
                        argcount = max(0, argcount - 1)
                    defaults = getattr(fn, "__defaults__", None) or ()
                    required_args = max(0, argcount - len(defaults))
                    res = fn() if required_args == 0 else fn(ev)
                    is_coro = bool(code.co_flags & (_CO_COROUTINE | _CO_ITERABLE_COROUTINE))
                else:
                    import inspect

                    sig = inspect.signature(fn)
                    req_params = [
                        p
                        for p in sig.parameters.values()
                        if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)
                        and p.default is p.empty
                    ]
                    res = fn() if not req_params else fn(ev)
                    is_coro = inspect.isawaitable(res)

                if is_coro or (hasattr(res, "__await__")):
                    import asyncio

                    asyncio.ensure_future(
                        self._run_async_handler(res, boundary_catcher, ev.name)
                    )
        except Exception as exc:  # noqa: BLE001
            if boundary_catcher is not None:
                with self._flush_guard():
                    boundary_catcher(exc)
            else:
                self._report_exception(exc, context="event", event_name=ev.name)

    async def _run_async_handler(
        self,
        coro: Any,
        boundary_catcher: Callable[[Exception], None] | None = None,
        event_name: str | None = None,
    ) -> None:
        try:
            with self._flush_guard():
                await coro
        except Exception as exc:  # noqa: BLE001
            if boundary_catcher is not None:
                with self._flush_guard():
                    boundary_catcher(exc)
            else:
                self._report_exception(exc, context="async_event", event_name=event_name)

    def _build_error_payload(
        self,
        exc: Exception,
        *,
        context: str,
        event_name: str | None = None,
    ) -> dict[str, Any]:
        msg = (
            f"{type(exc).__name__}: {exc}"
            if self._debug
            else "An application error occurred."
        )
        payload: dict[str, Any] = {
            "op": "runtime_error",
            "exc_type": type(exc).__name__,
            "message": msg,
            "context": context,
        }
        if event_name:
            payload["event_name"] = event_name
        if self._debug:
            frames = traceback.extract_tb(exc.__traceback__)
            app_frames = [f for f in frames if "/app/" in f.filename.replace("\\", "/")]
            chosen = app_frames[-1] if app_frames else (frames[-1] if frames else None)
            if chosen is not None:
                payload["filename"] = chosen.filename
                payload["lineno"] = chosen.lineno
                payload["function"] = chosen.name
            payload["traceback"] = "".join(
                traceback.format_exception(type(exc), exc, exc.__traceback__)
            )
        return payload

    def _report_exception(
        self,
        exc: Exception,
        *,
        context: str,
        event_name: str | None = None,
    ) -> None:
        payload = self._build_error_payload(exc, context=context, event_name=event_name)
        if self._on_structured_error is not None:
            self._on_structured_error(payload)
        elif self._on_error is not None:
            self._on_error(str(payload["message"]))
        else:
            self._emit_batch([payload])

    def _report_error(self, msg: str) -> None:
        if self._on_structured_error is not None:
            self._on_structured_error({"op": "runtime_error", "message": msg})
        elif self._on_error is not None:
            self._on_error(msg)
        else:
            self._emit_batch([{"op": "runtime_error", "message": msg}])

    def dispatch_canvas_event(self, node_id: str, payload: dict[str, Any]) -> None:
        canvas_obj = self._canvas_targets.get(node_id)
        if canvas_obj is None:
            return
        try:
            with self._flush_guard():
                canvas_obj.handle_raw_event(payload)
        except Exception as exc:  # noqa: BLE001
            self._report_exception(
                exc,
                context="canvas_event",
                event_name=str(payload.get("name", "")),
            )

    def dispatch_svg_event(self, node_id: str, payload: dict[str, Any]) -> None:
        svg_obj = self._svg_targets.get(node_id)
        if svg_obj is None:
            return
        try:
            with self._flush_guard():
                svg_obj.handle_raw_event(payload)
        except Exception as exc:  # noqa: BLE001
            self._report_exception(
                exc,
                context="svg_event",
                event_name=str(payload.get("name", "")),
            )

    def dispatch_view3d_event(self, node_id: str, payload: dict[str, Any]) -> None:
        view_obj = self._view3d_targets.get(node_id)
        if view_obj is None:
            return
        try:
            with self._flush_guard():
                view_obj.handle_raw_event(payload)
        except Exception as exc:  # noqa: BLE001
            self._report_exception(
                exc,
                context="view3d_event",
                event_name=str(payload.get("name", "")),
            )

    def dispose(self) -> None:
        if self._root_scope is not None:
            self._root_scope.dispose()
            self._root_scope = None
        self._handlers.clear()
        self._canvas_targets.clear()
        self._svg_targets.clear()
        self._view3d_targets.clear()
        self._queued_ops.clear()
