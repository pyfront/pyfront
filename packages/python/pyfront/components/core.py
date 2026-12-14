"""Phase 1 core UI component constructors."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal

from pyfront.browser_runtime.client.reactive import Computed, State
from pyfront.core.element import Element
from pyfront.reactive.signals import Action, Expr, Signal
from pyfront.styling.theme import validate_inline_style

ChildItem = (
    Element
    | str
    | int
    | float
    | Signal[Any]
    | Expr
    | State[Any]
    | Computed[Any]
    | Callable[[], Any]
)
BoolProp = bool | Signal[bool] | Expr | State[bool] | Computed[bool] | Callable[[], bool]
ReactiveProp = str | Signal[Any] | Expr | State[Any] | Computed[Any] | Callable[[], Any]
SpacingToken = Literal["none", "xs", "sm", "md", "lg", "xl"]
AlignToken = Literal["start", "center", "end", "stretch"]
JustifyToken = Literal["start", "center", "end", "between", "around"]


def _base_props(
    *,
    class_name: str | None = None,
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
        props["style"] = validate_inline_style(style)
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
) -> Element:
    """Root semantic page wrapper (`<main>`)."""
    return Element(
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
    class_name: str | None = None,
    style: dict[str, str | int | float] | None = None,
    test_id: str | None = None,
    key: str | None = None,
) -> Element:
    """Centered responsive width-constrained container."""
    return Element(
        type="Container",
        props=_base_props(
            class_name=class_name,
            style=style,
            test_id=test_id,
            extra={"max_width": max_width, "padding": padding},
        ),
        children=children,
        key=key,
    )


def Card(
    *children: ChildItem,
    padding: SpacingToken = "lg",
    gap: SpacingToken = "md",
    variant: Literal["default", "elevated", "outlined"] = "default",
    class_name: str | None = None,
    style: dict[str, str | int | float] | None = None,
    test_id: str | None = None,
    key: str | None = None,
) -> Element:
    """Surface card with border, padding, and elevation tokens."""
    return Element(
        type="Card",
        props=_base_props(
            class_name=class_name,
            style=style,
            test_id=test_id,
            extra={"padding": padding, "gap": gap, "variant": variant},
        ),
        children=children,
        key=key,
    )


def Column(
    *children: ChildItem,
    gap: SpacingToken = "md",
    align: AlignToken = "stretch",
    justify: JustifyToken = "start",
    class_name: str | None = None,
    style: dict[str, str | int | float] | None = None,
    test_id: str | None = None,
    key: str | None = None,
) -> Element:
    """Vertical flex layout container."""
    return Element(
        type="Column",
        props=_base_props(
            class_name=class_name,
            style=style,
            test_id=test_id,
            extra={"gap": gap, "align": align, "justify": justify},
        ),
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
) -> Element:
    """Horizontal flex layout container."""
    return Element(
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
) -> Element:
    """Configurable vertical or horizontal flex stack."""
    return Element(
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
) -> Element:
    """Semantic heading (`<h1>`–`<h6>`)."""
    if level not in (1, 2, 3, 4, 5, 6):
        raise ValueError(f"Heading level must be between 1 and 6, got {level!r}")
    return Element(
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
) -> Element:
    """Text block or inline span supporting mixed strings, Signals, and Exprs."""
    return Element(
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
    disabled: BoolProp = False,
    on_click: Action | None = None,
    aria_label: str | None = None,
    class_name: str | None = None,
    style: dict[str, str | int | float] | None = None,
    test_id: str | None = None,
    key: str | None = None,
) -> Element:
    """Accessible button supporting client actions and server callbacks."""
    events: dict[str, Action] = {}
    if on_click is not None:
        events["click"] = on_click
    return Element(
        type="Button",
        props=_base_props(
            class_name=class_name,
            style=style,
            test_id=test_id,
            extra={"variant": variant, "disabled": disabled, "aria_label": aria_label},
        ),
        events=events,
        children=children,
        key=key,
    )


def Input(
    *,
    label: str | None = None,
    placeholder: str = "",
    type: Literal["text", "email", "password", "number", "search", "url"] = "text",
    value: ReactiveProp = "",
    disabled: BoolProp = False,
    error: ReactiveProp | None = None,
    on_input: Action | None = None,
    on_change: Action | None = None,
    class_name: str | None = None,
    style: dict[str, str | int | float] | None = None,
    test_id: str | None = None,
    key: str | None = None,
) -> Element:
    """Accessible labeled `<input>` with client binding or server events."""
    events: dict[str, Action] = {}
    if on_input is not None:
        events["input"] = on_input
    if on_change is not None:
        events["change"] = on_change
    return Element(
        type="Input",
        props=_base_props(
            class_name=class_name,
            style=style,
            test_id=test_id,
            extra={
                "label": label,
                "placeholder": placeholder,
                "input_type": type,
                "value": value,
                "disabled": disabled,
                "error": error,
            },
        ),
        events=events,
        key=key,
    )


def Show(
    *children: ChildItem,
    when: bool | Signal[Any] | Expr | State[Any] | Computed[Any] | Callable[[], Any],
    fallback: Element | None = None,
    key: str | None = None,
) -> Element:
    """Client-reactive conditional rendering branch."""
    slots: dict[str, Element] = {}
    if fallback is not None:
        slots["fallback"] = fallback
    return Element(
        type="Show",
        props={"when": when},
        children=children,
        slots=slots,
        key=key,
    )
