"""Client-side Python SPA router with nested layouts, typed params, guards, and History sync."""

from __future__ import annotations

import inspect
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs

from .browser import _TRANSPORT, browser
from .components import ChildItem, Column, Heading, Text, VNode
from .context import Context, create_context, use_context

_PARAM_PATTERN = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)(?::([a-zA-Z_]+))?\}")

_CONVERTERS: dict[str, tuple[str, Callable[[str], Any]]] = {
    "str": (r"[^/]+", str),
    "int": (r"-?\d+", int),
    "float": (r"-?\d+(?:\.\d+)?", float),
    "path": (r".+", str),
}

GuardFn = Callable[["RouteMatch"], str | bool | None] | Callable[[], str | bool | None]
LayoutFn = Callable[[], Any]


@dataclass(frozen=True, slots=True)
class RouteMatch:
    """Resolved client route match including typed path params and parsed query string."""

    pattern: str
    path: str
    search: str
    params: dict[str, Any]
    query: dict[str, list[str]]
    query_single: dict[str, str]
    handler: Callable[..., Any]
    layouts: tuple[LayoutFn, ...] = ()
    guards: tuple[GuardFn, ...] = ()
    name: str | None = None


_CURRENT_MATCH_CTX: Context[Callable[[], RouteMatch | None] | None] = create_context(
    None,
    name="pyfront_route_match",
)
_OUTLET_CTX: Context[Callable[[], Any] | None] = create_context(
    None,
    name="pyfront_router_outlet",
)


def _compile_route_pattern(
    pattern: str,
) -> tuple[re.Pattern[str], dict[str, Callable[[str], Any]]]:
    normalized = "/" + pattern.strip("/") if pattern.strip("/") else "/"
    converters: dict[str, Callable[[str], Any]] = {}
    regex_parts: list[str] = ["^"]
    pos = 0

    for m in _PARAM_PATTERN.finditer(normalized):
        literal = normalized[pos : m.start()]
        if literal:
            regex_parts.append(re.escape(literal))
        name = m.group(1)
        kind = m.group(2) or "str"
        sub_pat, conv = _CONVERTERS.get(kind, _CONVERTERS["str"])
        converters[name] = conv
        regex_parts.append(f"(?P<{name}>{sub_pat})")
        pos = m.end()

    tail = normalized[pos:]
    if tail:
        regex_parts.append(re.escape(tail))
    regex_parts.append("$")
    return re.compile("".join(regex_parts)), converters


def _split_full_path(full_path: str) -> tuple[str, str]:
    raw = (full_path or "/").strip()
    if "?" in raw:
        pathname, search = raw.split("?", 1)
    else:
        pathname, search = raw, ""
    clean_path = "/" + pathname.strip("/") if pathname.strip("/") else "/"
    return clean_path, search


def _parse_search(search: str) -> tuple[dict[str, list[str]], dict[str, str]]:
    parsed = parse_qs(search, keep_blank_values=True)
    single = {k: vals[-1] if vals else "" for k, vals in parsed.items()}
    return parsed, single


def _call_with_match(fn: Callable[..., Any], match: RouteMatch) -> Any:
    sig = inspect.signature(fn)
    params = sig.parameters
    if not params:
        return fn()
    kwargs: dict[str, Any] = {}
    accepts_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
    for p_name, p in params.items():
        if p.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
            continue
        if p_name == "match":
            kwargs[p_name] = match
        elif p_name == "params":
            kwargs[p_name] = match.params
        elif p_name == "query":
            kwargs[p_name] = match.query_single
        elif p_name in match.params:
            kwargs[p_name] = match.params[p_name]
    if accepts_var_kw:
        for k, v in match.params.items():
            kwargs.setdefault(k, v)
    return fn(**kwargs)


def _call_guard(fn: GuardFn, match: RouteMatch) -> str | bool | None:
    sig = inspect.signature(fn)
    if not sig.parameters:
        return fn()  # type: ignore[call-arg]
    return fn(match)  # type: ignore[arg-type, call-arg]


@dataclass(slots=True)
class Route:
    """Route definition pairing a URL pattern with a component handler, layouts, and guards."""

    pattern: str
    handler: Callable[..., Any]
    layouts: tuple[LayoutFn, ...] = ()
    guards: tuple[GuardFn, ...] = ()
    name: str | None = None
    _regex: re.Pattern[str] = field(init=False, repr=False)
    _converters: dict[str, Callable[[str], Any]] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self.pattern = "/" + self.pattern.strip("/") if self.pattern.strip("/") else "/"
        self._regex, self._converters = _compile_route_pattern(self.pattern)

    def match(self, full_path: str) -> RouteMatch | None:
        pathname, search = _split_full_path(full_path)
        m = self._regex.match(pathname)
        if m is None:
            return None
        typed_params: dict[str, Any] = {}
        for key, raw_val in m.groupdict().items():
            conv = self._converters.get(key, str)
            try:
                typed_params[key] = conv(raw_val)
            except (TypeError, ValueError):
                return None
        query, query_single = _parse_search(search)
        return RouteMatch(
            pattern=self.pattern,
            path=pathname,
            search=search,
            params=typed_params,
            query=query,
            query_single=query_single,
            handler=self.handler,
            layouts=self.layouts,
            guards=self.guards,
            name=self.name,
        )


def route(
    path: str,
    handler: Callable[..., Any],
    *,
    layout: LayoutFn | Sequence[LayoutFn] | None = None,
    guard: GuardFn | Sequence[GuardFn] | None = None,
    name: str | None = None,
) -> Route:
    """Create a declarative `Route` entry for `Router`."""
    layouts: tuple[LayoutFn, ...]
    if layout is None:
        layouts = ()
    elif isinstance(layout, Sequence):
        layouts = tuple(layout)
    else:
        layouts = (layout,)

    guards: tuple[GuardFn, ...]
    if guard is None:
        guards = ()
    elif isinstance(guard, Sequence):
        guards = tuple(guard)
    else:
        guards = (guard,)

    return Route(pattern=path, handler=handler, layouts=layouts, guards=guards, name=name)


class RouteGroup:
    """Nested route group sharing a URL prefix, layout, and route guards."""

    def __init__(
        self,
        router: Router,
        prefix: str,
        *,
        layouts: tuple[LayoutFn, ...] = (),
        guards: tuple[GuardFn, ...] = (),
    ) -> None:
        self._router = router
        clean = "/" + prefix.strip("/") if prefix.strip("/") else ""
        self._prefix = clean
        self._layouts = layouts
        self._guards = guards

    def _join(self, path: str) -> str:
        tail = "/" + path.strip("/") if path.strip("/") else ""
        if not self._prefix and not tail:
            return "/"
        return f"{self._prefix}{tail}" or "/"

    def route(
        self,
        path: str,
        *,
        layout: LayoutFn | None = None,
        guard: GuardFn | None = None,
        name: str | None = None,
    ) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        merged_layouts = (*self._layouts, layout) if layout is not None else self._layouts
        merged_guards = (*self._guards, guard) if guard is not None else self._guards

        def _decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
            self._router.add_route(
                self._join(path),
                fn,
                layouts=merged_layouts,
                guards=merged_guards,
                name=name,
            )
            return fn

        return _decorator

    def group(
        self,
        prefix: str,
        *,
        layout: LayoutFn | None = None,
        guard: GuardFn | None = None,
    ) -> RouteGroup:
        merged_layouts = (*self._layouts, layout) if layout is not None else self._layouts
        merged_guards = (*self._guards, guard) if guard is not None else self._guards
        return RouteGroup(
            self._router,
            self._join(prefix),
            layouts=merged_layouts,
            guards=merged_guards,
        )


def _default_not_found(path: str) -> VNode:
    return Column(
        Heading("404 — Page Not Found", level=2),
        Text(f"No route matched '{path}'."),
        gap="md",
        style={"padding": "24px"},
    )


class Router:
    """Browser-executed SPA router with nested persistent layouts and route guards."""

    def __init__(
        self,
        routes: Sequence[Route] = (),
        *,
        layout: LayoutFn | None = None,
        not_found: Callable[[str], Any] | None = None,
    ) -> None:
        self._routes: list[Route] = list(routes)
        self._default_layout = layout
        self._not_found = not_found or _default_not_found

    def add_route(
        self,
        path: str,
        handler: Callable[..., Any],
        *,
        layouts: Sequence[LayoutFn] = (),
        guards: Sequence[GuardFn] = (),
        name: str | None = None,
    ) -> Route:
        resolved_layouts = tuple(layouts)
        if not resolved_layouts and self._default_layout is not None:
            resolved_layouts = (self._default_layout,)
        r = Route(
            pattern=path,
            handler=handler,
            layouts=resolved_layouts,
            guards=tuple(guards),
            name=name,
        )
        self._routes.append(r)
        return r

    def route(
        self,
        path: str,
        *,
        layout: LayoutFn | None = None,
        guard: GuardFn | None = None,
        name: str | None = None,
    ) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        layouts: tuple[LayoutFn, ...] = ()
        if layout is not None:
            layouts = (
                (self._default_layout, layout)
                if self._default_layout is not None and self._default_layout is not layout
                else (layout,)
            )
        elif self._default_layout is not None:
            layouts = (self._default_layout,)
        guards: tuple[GuardFn, ...] = (guard,) if guard is not None else ()

        def _decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
            self.add_route(path, fn, layouts=layouts, guards=guards, name=name)
            return fn

        return _decorator

    def page(
        self,
        path: str,
        *,
        layout: LayoutFn | None = None,
        guard: GuardFn | None = None,
        name: str | None = None,
    ) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        """Alias for `@router.route(...)`."""
        return self.route(path, layout=layout, guard=guard, name=name)

    def group(
        self,
        prefix: str,
        *,
        layout: LayoutFn | None = None,
        guard: GuardFn | None = None,
    ) -> RouteGroup:
        layouts: tuple[LayoutFn, ...] = ()
        if self._default_layout is not None and layout is not None:
            layouts = (self._default_layout, layout)
        elif layout is not None:
            layouts = (layout,)
        elif self._default_layout is not None:
            layouts = (self._default_layout,)
        guards: tuple[GuardFn, ...] = (guard,) if guard is not None else ()
        return RouteGroup(self, prefix, layouts=layouts, guards=guards)

    def match(self, full_path: str) -> RouteMatch | None:
        """Match a URL path without applying navigation side-effects."""
        for r in self._routes:
            matched = r.match(full_path)
            if matched is not None:
                return matched
        return None

    def resolve(self, full_path: str, *, max_redirects: int = 5) -> tuple[RouteMatch | None, str]:
        """Resolve a route while evaluating guards and safe redirect hops."""
        current = full_path
        for _ in range(max_redirects):
            matched = self.match(current)
            if matched is None:
                return None, current
            redirect_target: str | None = None
            denied = False
            for guard_fn in matched.guards:
                decision = _call_guard(guard_fn, matched)
                if isinstance(decision, str):
                    redirect_target = decision
                    break
                if decision is False:
                    denied = True
                    break
            if redirect_target is not None and redirect_target != current:
                current = redirect_target
                continue
            if denied:
                return None, current
            return matched, current
        return self.match(current), current

    def _sync_redirect(self, final_path: str) -> None:
        clean = final_path if final_path.startswith("/") else f"/{final_path}"
        if clean == _TRANSPORT._path:
            return
        _TRANSPORT._path = clean
        _TRANSPORT._path_state._value = clean
        _TRANSPORT.notify("location", "replace", [clean])

    def _current_resolution(self) -> tuple[RouteMatch | None, str]:
        raw = browser.location.full_path
        matched, final_path = self.resolve(raw)
        if final_path != raw:
            self._sync_redirect(final_path)
        return matched, final_path

    def _get_match(self) -> RouteMatch | None:
        m, _ = self._current_resolution()
        return m

    def _render_leaf(self) -> Any:
        with _CURRENT_MATCH_CTX.provide(self._get_match):
            matched, final_path = self._current_resolution()
            if matched is None:
                pathname, _ = _split_full_path(final_path)
                return self._not_found(pathname)
            return _call_with_match(matched.handler, matched)

    def _wrap_layouts(self, layouts: tuple[LayoutFn, ...]) -> Any:
        if not layouts:
            return self._render_leaf()

        def _chain(index: int) -> Any:
            if index >= len(layouts):
                return self._render_leaf()
            layout_fn = layouts[index]
            with _OUTLET_CTX.provide(lambda: _chain(index + 1)):
                return layout_fn()

        return _chain(0)

    def view(self, *, key: str | None = None) -> VNode:
        """Return a reactive Router root VNode keeping persistent layouts mounted."""

        def _layout_key() -> tuple[Any, ...]:
            matched, final_path = self._current_resolution()
            if matched is None:
                pathname, _ = _split_full_path(final_path)
                return ("not_found", pathname)
            if not matched.layouts:
                return ("route", id(matched.handler), matched.path, matched.search)
            return tuple(id(fn) for fn in matched.layouts)

        def _render_outer() -> Any:
            with _CURRENT_MATCH_CTX.provide(self._get_match):
                matched, final_path = self._current_resolution()
                if matched is None:
                    pathname, _ = _split_full_path(final_path)
                    return self._not_found(pathname)
                if not matched.layouts:
                    return _call_with_match(matched.handler, matched)
                return self._wrap_layouts(matched.layouts)

        return VNode(
            type="Dynamic",
            props={
                "render": _render_outer,
                "key_fn": _layout_key,
            },
            key=key,
        )

    def __call__(self, *, key: str | None = None) -> VNode:
        return self.view(key=key)


def Outlet(*, key: str | None = None) -> VNode:
    """Render the active nested child route inside a layout component."""
    next_render = use_context(_OUTLET_CTX)
    match_getter = use_context(_CURRENT_MATCH_CTX)

    def _leaf_key() -> tuple[Any, ...]:
        if match_getter is None:
            return (browser.location.full_path,)
        m = match_getter()
        if m is None:
            return ("none", browser.location.full_path)
        return (id(m.handler), m.path, m.search)

    def _render_child() -> Any:
        if next_render is None:
            return Column()
        return next_render()

    return VNode(
        type="Dynamic",
        props={
            "render": _render_child,
            "key_fn": _leaf_key,
        },
        key=key,
    )


def navigate(path: str, *, replace: bool = False) -> None:
    """Navigate client-side via History API without triggering a full page reload."""
    if replace:
        browser.location.replace(path)
    else:
        browser.location.navigate(path)


def use_route() -> RouteMatch | None:
    """Read the current matched `RouteMatch` inside a route component or layout."""
    getter = use_context(_CURRENT_MATCH_CTX)
    if getter is not None:
        return getter()
    return None


def use_params() -> dict[str, Any]:
    """Read typed route path parameters for the active route."""
    match = use_route()
    return dict(match.params) if match is not None else {}


def use_search_params() -> dict[str, str]:
    """Read single-value URL query parameters for the active route."""
    match = use_route()
    if match is not None:
        return dict(match.query_single)
    _, single = _parse_search(browser.location.search)
    return single


def Link(
    *children: ChildItem,
    to: str,
    replace: bool = False,
    exact: bool = False,
    class_name: str | None = None,
    active_class: str = "pf-link-active",
    style: dict[str, str | int | float] | None = None,
    test_id: str | None = None,
    key: str | None = None,
) -> VNode:
    """Declarative SPA navigation link (`<a>`) updating History without page reload."""
    clean_to = "/" + to.strip("/") if to.strip("/") else "/"

    def _is_active() -> bool:
        cur = "/" + browser.location.path.strip("/") if browser.location.path.strip("/") else "/"
        if exact or clean_to == "/":
            return cur == clean_to
        return cur == clean_to or cur.startswith(f"{clean_to}/")

    def _computed_class() -> str:
        parts = ["pf-link"]
        if class_name:
            parts.append(class_name)
        if _is_active() and active_class:
            parts.append(active_class)
        return " ".join(parts)

    props: dict[str, Any] = {
        "href": to,
        "class_name": _computed_class,
        "active": _is_active,
    }
    if style is not None:
        props["style"] = style
    if test_id is not None:
        props["test_id"] = test_id

    return VNode(
        type="Link",
        props=props,
        events={"click": lambda: navigate(to, replace=replace)},
        children=children,
        key=key,
    )
