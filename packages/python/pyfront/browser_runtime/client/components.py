"""Python-native UI components executing inside the Pyodide browser runtime."""

from __future__ import annotations

import functools
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from .reactive import Computed, State, state

_SAFE_CSS_PROP_RE = re.compile(r"^[a-zA-Z-][a-zA-Z0-9-]{0,63}$")
_SAFE_CUSTOM_TAGS = frozenset(
    {
        "div",
        "span",
        "section",
        "article",
        "header",
        "footer",
        "aside",
        "main",
        "ul",
        "ol",
        "li",
        "code",
        "pre",
        "strong",
        "em",
        "small",
        "time",
        "figure",
        "figcaption",
    }
)
_UNSAFE_CSS_VALUE_RE = re.compile(
    r"(javascript:|expression\s*\(|behavior\s*:|@import|</style|data:\s*text/html)",
    re.IGNORECASE,
)


def validate_style(style: dict[str, str | int | float] | None) -> dict[str, str] | None:
    if style is None:
        return None
    if not isinstance(style, dict):
        raise TypeError("style must be a dict mapping CSS property names to string/number values.")
    clean: dict[str, str] = {}
    for prop, raw_val in style.items():
        if not isinstance(prop, str) or not _SAFE_CSS_PROP_RE.match(prop):
            raise ValueError(f"Invalid CSS property name: {prop!r}")
        val = str(raw_val)
        if _UNSAFE_CSS_VALUE_RE.search(val):
            raise ValueError(f"Unsafe CSS value for property {prop!r}")
        clean[prop] = val
    return clean


@dataclass(frozen=True, slots=True)
class VNode:
    """Component virtual node constructed and updated by browser Python."""

    type: str
    props: dict[str, Any] = field(default_factory=dict)
    events: dict[str, Callable[..., Any]] = field(default_factory=dict)
    children: tuple[Any, ...] = ()
    slots: dict[str, VNode] = field(default_factory=dict)
    key: str | None = None


class _Renderable(Protocol):
    def to_vnode(self) -> VNode: ...


ChildItem = VNode | _Renderable | str | int | float | State[Any] | Computed[Any] | Callable[[], Any]
ReactiveStr = str | State[Any] | Computed[Any] | Callable[[], Any]
SpacingToken = Literal["none", "xs", "sm", "md", "lg", "xl"]
AlignToken = Literal["start", "center", "end", "stretch"]
JustifyToken = Literal["start", "center", "end", "between", "around"]


def _base_props(
    *,
    class_name: ReactiveStr | None = None,
    style: dict[str, str | int | float] | None = None,
    test_id: str | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    props: dict[str, Any] = {}
    if extra:
        for k, v in extra.items():
            if v is not None:
                props[k] = v
    if class_name is not None:
        props["class_name"] = class_name
    if style is not None:
        if isinstance(style, (State, Computed)):
            src_state = style
            props["style"] = lambda s=src_state: validate_style(s.value)
        elif callable(style):
            src_fn = style
            props["style"] = lambda fn=src_fn: validate_style(fn())
        else:
            props["style"] = validate_style(style)
    if test_id is not None:
        props["test_id"] = test_id
    return props


def Page(
    *children: ChildItem,
    title: str | None = None,
    max_width: str = "1120px",
    padding: SpacingToken = "lg",
    class_name: str | None = None,
    style: dict[str, str | int | float] | None = None,
    test_id: str | None = None,
    key: str | None = None,
) -> VNode:
    return VNode(
        type="Page",
        props=_base_props(
            class_name=class_name,
            style=style,
            test_id=test_id,
            extra={"title": title, "max_width": max_width, "padding": padding},
        ),
        children=children,
        key=key,
    )


def Container(
    *children: ChildItem,
    max_width: str = "1120px",
    padding: SpacingToken = "md",
    on_drop: Callable[..., Any] | None = None,
    class_name: str | None = None,
    style: dict[str, str | int | float] | None = None,
    test_id: str | None = None,
    key: str | None = None,
) -> VNode:
    events = {"drop": on_drop} if on_drop is not None else {}
    return VNode(
        type="Container",
        props=_base_props(
            class_name=class_name,
            style=style,
            test_id=test_id,
            extra={"max_width": max_width, "padding": padding},
        ),
        events=events,
        children=children,
        key=key,
    )


def Card(
    *children: ChildItem,
    padding: SpacingToken = "lg",
    gap: SpacingToken = "md",
    variant: Literal["default", "elevated", "outlined"] = "default",
    on_drop: Callable[..., Any] | None = None,
    class_name: str | None = None,
    style: dict[str, str | int | float] | None = None,
    test_id: str | None = None,
    key: str | None = None,
) -> VNode:
    events = {"drop": on_drop} if on_drop is not None else {}
    return VNode(
        type="Card",
        props=_base_props(
            class_name=class_name,
            style=style,
            test_id=test_id,
            extra={"padding": padding, "gap": gap, "variant": variant},
        ),
        events=events,
        children=children,
        key=key,
    )


def Column(
    *children: ChildItem,
    gap: SpacingToken = "md",
    align: AlignToken = "stretch",
    justify: JustifyToken = "start",
    on_drop: Callable[..., Any] | None = None,
    class_name: str | None = None,
    style: dict[str, str | int | float] | None = None,
    test_id: str | None = None,
    key: str | None = None,
) -> VNode:
    events = {"drop": on_drop} if on_drop is not None else {}
    return VNode(
        type="Column",
        props=_base_props(
            class_name=class_name,
            style=style,
            test_id=test_id,
            extra={"gap": gap, "align": align, "justify": justify},
        ),
        events=events,
        children=children,
        key=key,
    )


def Row(
    *children: ChildItem,
    gap: SpacingToken = "md",
    align: AlignToken = "center",
    justify: JustifyToken = "start",
    wrap: bool = True,
    class_name: str | None = None,
    style: dict[str, str | int | float] | None = None,
    test_id: str | None = None,
    key: str | None = None,
) -> VNode:
    return VNode(
        type="Row",
        props=_base_props(
            class_name=class_name,
            style=style,
            test_id=test_id,
            extra={"gap": gap, "align": align, "justify": justify, "wrap": wrap},
        ),
        children=children,
        key=key,
    )


def Stack(
    *children: ChildItem,
    direction: Literal["vertical", "horizontal"] = "vertical",
    gap: SpacingToken = "md",
    align: AlignToken = "stretch",
    justify: JustifyToken = "start",
    class_name: str | None = None,
    style: dict[str, str | int | float] | None = None,
    test_id: str | None = None,
    key: str | None = None,
) -> VNode:
    return VNode(
        type="Stack",
        props=_base_props(
            class_name=class_name,
            style=style,
            test_id=test_id,
            extra={
                "direction": direction,
                "gap": gap,
                "align": align,
                "justify": justify,
            },
        ),
        children=children,
        key=key,
    )


def Heading(
    *children: ChildItem,
    level: Literal[1, 2, 3, 4, 5, 6] = 1,
    class_name: str | None = None,
    style: dict[str, str | int | float] | None = None,
    test_id: str | None = None,
    key: str | None = None,
) -> VNode:
    if level not in (1, 2, 3, 4, 5, 6):
        raise ValueError(f"Heading level must be between 1 and 6, got {level!r}")
    return VNode(
        type="Heading",
        props=_base_props(
            class_name=class_name,
            style=style,
            test_id=test_id,
            extra={"level": level},
        ),
        children=children,
        key=key,
    )


def Text(
    *children: ChildItem,
    muted: bool = False,
    size: Literal["sm", "md", "lg"] = "md",
    as_: Literal["p", "span", "code"] = "p",
    class_name: str | None = None,
    style: dict[str, str | int | float] | None = None,
    test_id: str | None = None,
    key: str | None = None,
) -> VNode:
    return VNode(
        type="Text",
        props=_base_props(
            class_name=class_name,
            style=style,
            test_id=test_id,
            extra={"muted": muted, "size": size, "as": as_},
        ),
        children=children,
        key=key,
    )


def Button(
    *children: ChildItem,
    variant: Literal["primary", "secondary", "ghost", "danger"] = "primary",
    type: Literal["button", "submit", "reset"] = "button",
    disabled: bool | State[bool] | Computed[bool] | Callable[[], bool] = False,
    on_click: Callable[..., Any] | None = None,
    aria_label: str | None = None,
    class_name: ReactiveStr | None = None,
    style: dict[str, str | int | float] | None = None,
    test_id: str | None = None,
    key: str | None = None,
) -> VNode:
    events: dict[str, Callable[..., Any]] = {}
    if on_click is not None:
        events["click"] = on_click
    return VNode(
        type="Button",
        props=_base_props(
            class_name=class_name,
            style=style,
            test_id=test_id,
            extra={
                "variant": variant,
                "button_type": type,
                "disabled": disabled,
                "aria_label": aria_label,
            },
        ),
        events=events,
        children=children,
        key=key,
    )


def Input(
    *,
    label: str | None = None,
    placeholder: str = "",
    type: Literal[
        "text", "email", "password", "number", "search", "url", "range", "color"
    ] = "text",
    value: str | int | float | State[Any] | Computed[Any] | Callable[[], Any] = "",
    min_value: int | float | None = None,
    max_value: int | float | None = None,
    step: int | float | str | None = None,
    disabled: bool | State[bool] | Computed[bool] | Callable[[], bool] = False,
    error: str | State[Any] | Computed[Any] | Callable[[], Any] | None = None,
    on_input: Callable[..., Any] | None = None,
    on_change: Callable[..., Any] | None = None,
    class_name: str | None = None,
    style: dict[str, str | int | float] | None = None,
    test_id: str | None = None,
    key: str | None = None,
) -> VNode:
    events: dict[str, Callable[..., Any]] = {}
    if on_input is not None:
        events["input"] = on_input
    if on_change is not None:
        events["change"] = on_change
    extra: dict[str, Any] = {
        "label": label,
        "placeholder": placeholder,
        "input_type": type,
        "value": value,
        "disabled": disabled,
        "error": error,
    }
    if min_value is not None:
        extra["min_value"] = min_value
    if max_value is not None:
        extra["max_value"] = max_value
    if step is not None:
        extra["step"] = step
    return VNode(
        type="Input",
        props=_base_props(
            class_name=class_name,
            style=style,
            test_id=test_id,
            extra=extra,
        ),
        events=events,
        key=key,
    )


def Show(
    *children: ChildItem,
    when: bool | State[Any] | Computed[Any] | Callable[[], Any],
    fallback: VNode | None = None,
    key: str | None = None,
) -> VNode:
    slots: dict[str, VNode] = {}
    if fallback is not None:
        slots["fallback"] = fallback
    return VNode(
        type="Show",
        props={"when": when},
        children=children,
        slots=slots,
        key=key,
    )


def component(fn: Callable[..., VNode]) -> Callable[..., VNode]:
    """Mark a Python function as a reusable PyFront component."""

    @functools.wraps(fn)
    def _wrapped(*args: Any, **kwargs: Any) -> VNode:
        return fn(*args, **kwargs)

    _wrapped.__dict__["__pyfront_component__"] = True
    return _wrapped


def client(fn: Callable[..., Any]) -> Callable[..., Any]:
    """Mark a top-level function or class for browser execution in single-file PyFront apps."""
    fn.__dict__["__pyfront_target__"] = "client"
    return fn


def Dynamic(
    render: Callable[[], Any],
    *,
    key_fn: Callable[[], Any] | None = None,
    key: str | None = None,
) -> VNode:
    """Mount and dynamically swap a reactive Python subtree."""
    props: dict[str, Any] = {"render": render}
    if key_fn is not None:
        props["key_fn"] = key_fn
    return VNode(type="Dynamic", props=props, key=key)


def ErrorBoundary(
    *children: ChildItem,
    fallback: Callable[[Exception, Callable[[], None]], VNode] | VNode,
    key: str | None = None,
) -> VNode:
    """Catch render or child event errors in Python and render `fallback(exc, reset)`."""
    return VNode(
        type="ErrorBoundary",
        props={"fallback": fallback},
        children=children,
        key=key,
    )


def For(
    each: Sequence[Any] | State[Any] | Computed[Any] | Callable[[], Sequence[Any]],
    render: Callable[[Any, int], ChildItem] | Callable[[Any], ChildItem],
    *,
    key_fn: Callable[[Any, int], str] | Callable[[Any], str] | None = None,
    fallback: VNode | None = None,
    class_name: str | None = None,
    style: dict[str, str | int | float] | None = None,
    test_id: str | None = None,
    key: str | None = None,
) -> VNode:
    """Keyed reactive list renderer emitting targeted insert/remove DOM patches."""
    slots: dict[str, VNode] = {}
    if fallback is not None:
        slots["fallback"] = fallback
    return VNode(
        type="For",
        props=_base_props(
            class_name=class_name,
            style=style,
            test_id=test_id,
            extra={"each": each, "render": render, "key_fn": key_fn},
        ),
        slots=slots,
        key=key,
    )


def Grid(
    *children: ChildItem,
    columns: int | str = 2,
    gap: SpacingToken = "md",
    min_col_width: str | None = None,
    class_name: str | None = None,
    style: dict[str, str | int | float] | None = None,
    test_id: str | None = None,
    key: str | None = None,
) -> VNode:
    """Responsive CSS grid container."""
    cols_css = (
        f"repeat(auto-fit, minmax({min_col_width}, 1fr))"
        if min_col_width is not None
        else (f"repeat({columns}, minmax(0, 1fr))" if isinstance(columns, int) else str(columns))
    )
    return VNode(
        type="Grid",
        props=_base_props(
            class_name=class_name,
            style=style,
            test_id=test_id,
            extra={"columns": cols_css, "gap": gap},
        ),
        children=children,
        key=key,
    )


def Divider(
    label: str | None = None,
    *,
    orientation: Literal["horizontal", "vertical"] = "horizontal",
    class_name: str | None = None,
    style: dict[str, str | int | float] | None = None,
    test_id: str | None = None,
    key: str | None = None,
) -> VNode:
    """Visual horizontal or vertical divider."""
    return VNode(
        type="Divider",
        props=_base_props(
            class_name=class_name,
            style=style,
            test_id=test_id,
            extra={"label": label, "orientation": orientation},
        ),
        key=key,
    )


def Badge(
    *children: ChildItem,
    variant: Literal["neutral", "primary", "success", "warning", "danger"] = "neutral",
    class_name: str | None = None,
    style: dict[str, str | int | float] | None = None,
    test_id: str | None = None,
    key: str | None = None,
) -> VNode:
    """Compact status pill component."""
    return VNode(
        type="Badge",
        props=_base_props(
            class_name=class_name,
            style=style,
            test_id=test_id,
            extra={"variant": variant},
        ),
        children=children,
        key=key,
    )


def Alert(
    *children: ChildItem,
    title: str | State[Any] | Computed[Any] | Callable[[], Any] | None = None,
    variant: Literal["info", "success", "warning", "danger"] = "info",
    class_name: str | None = None,
    style: dict[str, str | int | float] | None = None,
    test_id: str | None = None,
    key: str | None = None,
) -> VNode:
    """Accessible status/feedback callout banner."""
    return VNode(
        type="Alert",
        props=_base_props(
            class_name=class_name,
            style=style,
            test_id=test_id,
            extra={"title": title, "variant": variant},
        ),
        children=children,
        key=key,
    )


def Spinner(
    *,
    size: Literal["sm", "md", "lg"] = "md",
    label: str = "Loading...",
    class_name: str | None = None,
    style: dict[str, str | int | float] | None = None,
    test_id: str | None = None,
    key: str | None = None,
) -> VNode:
    """CSS activity spinner."""
    return VNode(
        type="Spinner",
        props=_base_props(
            class_name=class_name,
            style=style,
            test_id=test_id,
            extra={"size": size, "label": label},
        ),
        key=key,
    )


def Progress(
    value: float | int | State[Any] | Computed[Any] | Callable[[], Any] = 0,
    *,
    max: float | int = 100,
    label: str | State[Any] | Computed[Any] | Callable[[], Any] | None = None,
    class_name: str | None = None,
    style: dict[str, str | int | float] | None = None,
    test_id: str | None = None,
    key: str | None = None,
) -> VNode:
    """Accessible determinate progress bar."""
    return VNode(
        type="Progress",
        props=_base_props(
            class_name=class_name,
            style=style,
            test_id=test_id,
            extra={"value": value, "max": max, "label": label},
        ),
        key=key,
    )


def Textarea(
    *,
    label: str | None = None,
    placeholder: str = "",
    value: str | State[Any] | Computed[Any] | Callable[[], Any] = "",
    rows: int = 4,
    disabled: bool | State[bool] | Computed[bool] | Callable[[], bool] = False,
    error: str | State[Any] | Computed[Any] | Callable[[], Any] | None = None,
    on_input: Callable[..., Any] | None = None,
    on_change: Callable[..., Any] | None = None,
    class_name: str | None = None,
    style: dict[str, str | int | float] | None = None,
    test_id: str | None = None,
    key: str | None = None,
) -> VNode:
    """Multiline text input control."""
    events: dict[str, Callable[..., Any]] = {}
    if on_input is not None:
        events["input"] = on_input
    if on_change is not None:
        events["change"] = on_change
    return VNode(
        type="Textarea",
        props=_base_props(
            class_name=class_name,
            style=style,
            test_id=test_id,
            extra={
                "label": label,
                "placeholder": placeholder,
                "value": value,
                "rows": rows,
                "disabled": disabled,
                "error": error,
            },
        ),
        events=events,
        key=key,
    )


def Checkbox(
    label: str | None = None,
    *,
    checked: bool | State[bool] | Computed[bool] | Callable[[], bool] = False,
    disabled: bool | State[bool] | Computed[bool] | Callable[[], bool] = False,
    on_change: Callable[..., Any] | None = None,
    class_name: str | None = None,
    style: dict[str, str | int | float] | None = None,
    test_id: str | None = None,
    key: str | None = None,
) -> VNode:
    """Boolean checkbox input control."""
    events: dict[str, Callable[..., Any]] = {}
    if on_change is not None:
        events["change"] = on_change
    return VNode(
        type="Checkbox",
        props=_base_props(
            class_name=class_name,
            style=style,
            test_id=test_id,
            extra={"label": label, "checked": checked, "disabled": disabled},
        ),
        events=events,
        key=key,
    )


def Switch(
    label: str | None = None,
    *,
    checked: bool | State[bool] | Computed[bool] | Callable[[], bool] = False,
    disabled: bool | State[bool] | Computed[bool] | Callable[[], bool] = False,
    on_change: Callable[..., Any] | None = None,
    class_name: str | None = None,
    style: dict[str, str | int | float] | None = None,
    test_id: str | None = None,
    key: str | None = None,
) -> VNode:
    """Accessible toggle switch control."""
    events: dict[str, Callable[..., Any]] = {}
    if on_change is not None:
        def _on_click() -> Any:
            if isinstance(checked, State):
                nxt = not bool(checked.peek())
                checked.set(nxt)
                return on_change(nxt)
            return on_change()

        events["click"] = _on_click
    elif isinstance(checked, State):
        events["click"] = checked.toggle
    return VNode(
        type="Switch",
        props=_base_props(
            class_name=class_name,
            style=style,
            test_id=test_id,
            extra={"label": label, "checked": checked, "disabled": disabled},
        ),
        events=events,
        key=key,
    )


def _normalize_select_options(options: Sequence[tuple[str, str] | str]) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for item in options:
        if isinstance(item, tuple):
            out.append({"value": str(item[0]), "label": str(item[1])})
        else:
            out.append({"value": str(item), "label": str(item)})
    return out


def Select(
    options: Sequence[tuple[str, str] | str]
    | State[Any]
    | Computed[Any]
    | Callable[[], Sequence[tuple[str, str] | str]] = (),
    *,
    label: str | None = None,
    value: str | State[Any] | Computed[Any] | Callable[[], Any] = "",
    disabled: bool | State[bool] | Computed[bool] | Callable[[], bool] = False,
    error: str | State[Any] | Computed[Any] | Callable[[], Any] | None = None,
    on_change: Callable[..., Any] | None = None,
    class_name: str | None = None,
    style: dict[str, str | int | float] | None = None,
    test_id: str | None = None,
    key: str | None = None,
) -> VNode:
    """Dropdown `<select>` control."""
    opts_prop: Any
    if isinstance(options, (State, Computed)) or callable(options):
        opts_prop = lambda: _normalize_select_options(  # noqa: E731
            options.value if isinstance(options, (State, Computed)) else options()
        )
    else:
        opts_prop = _normalize_select_options(options)

    events: dict[str, Callable[..., Any]] = {}
    if on_change is not None:
        events["change"] = on_change
    return VNode(
        type="Select",
        props=_base_props(
            class_name=class_name,
            style=style,
            test_id=test_id,
            extra={
                "label": label,
                "options": opts_prop,
                "value": value,
                "disabled": disabled,
                "error": error,
            },
        ),
        events=events,
        key=key,
    )


def Tabs(
    items: Sequence[tuple[str, str, Callable[[], ChildItem] | ChildItem]],
    *,
    active: str | State[str] | None = None,
    on_change: Callable[[str], Any] | None = None,
    class_name: str | None = None,
    style: dict[str, str | int | float] | None = None,
    test_id: str | None = None,
    key: str | None = None,
) -> VNode:
    """Python-composed accessible Tabs executing panel switching locally."""
    first_id = items[0][0] if items else ""
    active_state: State[str]
    if isinstance(active, State):
        active_state = active
    else:
        active_state = state(active if active is not None else first_id, name="tabs_active")

    tab_map = {tid: panel for tid, _label, panel in items}

    def _select(tab_id: str) -> None:
        active_state.set(tab_id)
        if on_change is not None:
            on_change(tab_id)

    buttons: list[VNode] = []
    for tid, tab_label, _panel in items:
        buttons.append(
            Button(
                tab_label,
                variant="secondary",
                on_click=lambda target=tid: _select(target),
                class_name=lambda target=tid: (
                    "pf-tab-btn pf-tab-btn-active"
                    if active_state.value == target
                    else "pf-tab-btn"
                ),
                test_id=f"{test_id}-tab-{tid}" if test_id else f"tab-{tid}",
                key=f"{key or 'tabs'}-btn-{tid}",
            )
        )

    def _render_panel() -> Any:
        cur = active_state.value
        panel = tab_map.get(cur)
        if panel is None:
            return Column()
        return panel() if callable(panel) and not isinstance(panel, (State, Computed)) else panel

    classes = "pf-tabs" if not class_name else f"pf-tabs {class_name}"
    return Column(
        Row(*buttons, gap="xs", class_name="pf-tablist"),
        Dynamic(_render_panel, key_fn=lambda: active_state.value),
        gap="md",
        class_name=classes,
        style=style,
        test_id=test_id,
        key=key,
    )


def Modal(
    *children: ChildItem,
    open: bool | State[bool] | Computed[bool] | Callable[[], bool],
    title: str | State[Any] | Computed[Any] | Callable[[], Any] = "",
    on_close: Callable[[], Any] | None = None,
    footer: VNode | None = None,
    class_name: str | None = None,
    style: dict[str, str | int | float] | None = None,
    test_id: str | None = None,
    key: str | None = None,
) -> VNode:
    """Accessible dialog overlay rendered conditionally via `Show`."""

    def _close() -> None:
        if on_close is not None:
            on_close()
        elif isinstance(open, State):
            open.set(False)

    header = Row(
        Heading(title, level=3, key=f"{key or 'modal'}-title"),
        Button(
            "Close",
            variant="ghost",
            on_click=_close,
            test_id=f"{test_id}-close" if test_id else "modal-close",
            class_name="pf-modal-close",
        ),
        justify="between",
        align="center",
        class_name="pf-modal-header",
    )
    body_items: list[Any] = [header, Column(*children, gap="md", class_name="pf-modal-body")]
    if footer is not None:
        body_items.append(Row(footer, justify="end", gap="sm", class_name="pf-modal-footer"))

    dialog_card = VNode(
        type="ModalDialog",
        props=_base_props(
            class_name=class_name,
            style=style,
            test_id=test_id,
            extra={"title": title},
        ),
        events={"close": _close},
        children=tuple(body_items),
    )
    backdrop = VNode(
        type="ModalBackdrop",
        events={"click": _close},
        children=(dialog_card,),
    )
    return Show(backdrop, when=open, key=key)


@dataclass(frozen=True, slots=True)
class ToastItem:
    id: str
    message: str
    title: str | None = None
    variant: Literal["info", "success", "warning", "danger"] = "info"


_TOASTS_STATE: State[tuple[ToastItem, ...]] = state((), name="pyfront_toasts")
_TOAST_SEQ = 0


def dismiss_toast(toast_id: str) -> None:
    """Dismiss a toast notification by ID."""
    _TOASTS_STATE.update(lambda items: tuple(t for t in items if t.id != toast_id))


def push_toast(
    message: str,
    *,
    title: str | None = None,
    variant: Literal["info", "success", "warning", "danger"] = "info",
    duration_ms: int = 3500,
) -> str:
    """Add a transient client-side toast notification in browser Python."""
    global _TOAST_SEQ
    _TOAST_SEQ += 1
    tid = f"toast_{_TOAST_SEQ}"
    item = ToastItem(id=tid, message=message, title=title, variant=variant)
    _TOASTS_STATE.update(lambda items: (*items, item))
    if duration_ms > 0:
        try:
            import asyncio

            async def _auto_dismiss() -> None:
                await asyncio.sleep(duration_ms / 1000.0)
                dismiss_toast(tid)

            asyncio.ensure_future(_auto_dismiss())
        except RuntimeError:
            pass
    return tid


def ToastContainer(
    *,
    test_id: str | None = "toast-container",
    key: str | None = None,
) -> VNode:
    """Viewport toast notification outlet driven by reactive Python state."""

    def _render_toast(item: ToastItem, _idx: int) -> VNode:
        return Alert(
            Row(
                Text(item.message),
                Button(
                    "Dismiss",
                    variant="ghost",
                    on_click=lambda tid=item.id: dismiss_toast(tid),
                    test_id=f"dismiss-{item.id}",
                ),
                justify="between",
                align="center",
            ),
            title=item.title,
            variant=item.variant,
            class_name="pf-toast-item",
            test_id=f"toast-{item.id}",
            key=item.id,
        )

    return VNode(
        type="ToastContainer",
        props=_base_props(test_id=test_id),
        children=(For(_TOASTS_STATE, _render_toast, key_fn=lambda item, _i: item.id),),
        key=key,
    )


def Table(
    columns: Sequence[tuple[str, str]],
    rows: Sequence[dict[str, Any]]
    | State[Any]
    | Computed[Any]
    | Callable[[], Sequence[dict[str, Any]]] = (),
    *,
    empty_text: str = "No records found.",
    on_row_click: Callable[[dict[str, Any]], Any] | None = None,
    class_name: str | None = None,
    style: dict[str, str | int | float] | None = None,
    test_id: str | None = None,
    key: str | None = None,
) -> VNode:
    """Data table rendered from Python column definitions and row dicts."""
    col_defs = [{"key": str(k), "label": str(lbl)} for k, lbl in columns]

    def _render_body() -> VNode:
        current_rows = (
            rows.value
            if isinstance(rows, (State, Computed))
            else (rows() if callable(rows) else rows)
        )
        if not current_rows:
            return VNode(
                type="TableEmpty",
                props={"colspan": max(1, len(col_defs)), "text": empty_text},
            )
        row_nodes: list[VNode] = []
        for idx, record in enumerate(current_rows):
            cells = tuple(
                VNode(
                    type="TableCell",
                    props={
                        "text": "" if record.get(c["key"]) is None else str(record.get(c["key"]))
                    },
                    key=f"c-{idx}-{c['key']}",
                )
                for c in col_defs
            )
            ev: dict[str, Callable[..., Any]] = {}
            if on_row_click is not None:
                row_cb = on_row_click
                ev["click"] = lambda rec=record, fn=row_cb: fn(rec)
            row_nodes.append(
                VNode(
                    type="TableRow",
                    props={"clickable": on_row_click is not None},
                    events=ev,
                    children=cells,
                    key=str(record.get("id", idx)),
                )
            )
        return VNode(type="TableBody", children=tuple(row_nodes))

    return VNode(
        type="Table",
        props=_base_props(
            class_name=class_name,
            style=style,
            test_id=test_id,
            extra={"columns": col_defs},
        ),
        children=(Dynamic(_render_body),),
        key=key,
    )


def Navigation(
    *children: ChildItem,
    label: str = "Primary Navigation",
    class_name: str | None = None,
    style: dict[str, str | int | float] | None = None,
    test_id: str | None = None,
    key: str | None = None,
) -> VNode:
    """Semantic `<nav>` landmark container."""
    return VNode(
        type="Navigation",
        props=_base_props(
            class_name=class_name,
            style=style,
            test_id=test_id,
            extra={"label": label},
        ),
        children=children,
        key=key,
    )


def Sidebar(
    *children: ChildItem,
    title: str | None = None,
    class_name: str | None = None,
    style: dict[str, str | int | float] | None = None,
    test_id: str | None = None,
    key: str | None = None,
) -> VNode:
    """Responsive `<aside>` sidebar container."""
    return VNode(
        type="Sidebar",
        props=_base_props(
            class_name=class_name,
            style=style,
            test_id=test_id,
            extra={"title": title},
        ),
        children=children,
        key=key,
    )


def CustomElement(
    tag: str,
    *children: ChildItem,
    props: dict[str, Any] | None = None,
    events: dict[str, Callable[..., Any]] | None = None,
    class_name: str | None = None,
    style: dict[str, str | int | float] | None = None,
    test_id: str | None = None,
    key: str | None = None,
) -> VNode:
    """Safe HTML element escape hatch constrained to vetted structural tags."""
    clean_tag = tag.strip().lower()
    if clean_tag not in _SAFE_CUSTOM_TAGS:
        raise ValueError(f"Unsupported CustomElement tag {tag!r}.")
    extra: dict[str, Any] = {"tag": clean_tag}
    if props:
        for pk, pv in props.items():
            if pk.lower().startswith("on") or pk.lower() in {"innerhtml", "outerhtml", "srcdoc"}:
                raise ValueError(f"Unsafe prop {pk!r} is forbidden on CustomElement.")
            extra[pk] = pv
    return VNode(
        type="CustomElement",
        props=_base_props(class_name=class_name, style=style, test_id=test_id, extra=extra),
        events=dict(events or {}),
        children=children,
        key=key,
    )
