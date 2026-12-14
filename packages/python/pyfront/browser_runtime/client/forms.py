"""Client-side Python form state, validation, and submission management."""

from __future__ import annotations

import inspect
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from .components import VNode
from .reactive import Computed, State, batch, computed, state

Validator = Callable[[Any], str | None]


def required(message: str = "This field is required.") -> Validator:
    def _validate(val: Any) -> str | None:
        if val is None or (isinstance(val, str) and not val.strip()):
            return message
        return None

    return _validate


def min_length(length: int, message: str | None = None) -> Validator:
    def _validate(val: Any) -> str | None:
        s = "" if val is None else str(val).strip()
        if len(s) < length:
            return message or f"Must be at least {length} characters."
        return None

    return _validate


def email_validator(message: str = "Enter a valid email address.") -> Validator:
    def _validate(val: Any) -> str | None:
        s = "" if val is None else str(val).strip()
        if not s:
            return None
        if "@" not in s or "." not in s.split("@", 1)[-1]:
            return message
        return None

    return _validate


class FieldState:
    """Reactive state and validation rules for a single form field."""

    def __init__(
        self,
        name: str,
        initial: Any = "",
        *,
        validators: Sequence[Validator] = (),
    ) -> None:
        self.name = name
        self.initial = initial
        self._validators = tuple(validators)
        self.value_state: State[Any] = state(initial, name=f"field:{name}")
        self.error_state: State[str] = state("", name=f"field_err:{name}")
        self.touched: State[bool] = state(False, name=f"field_touched:{name}")
        self.dirty: Computed[bool] = computed(lambda: self.value_state.value != self.initial)

    @property
    def value(self) -> Any:
        return self.value_state.value

    @property
    def error(self) -> str:
        return self.error_state.value

    def set_value(self, new_val: Any, *, validate_now: bool = True) -> None:
        with batch():
            self.touched.set(True)
            self.value_state.set(new_val)
            if validate_now:
                self.validate()

    def validate(self) -> bool:
        val = self.value_state.peek()
        for fn in self._validators:
            msg = fn(val)
            if msg:
                self.error_state.set(msg)
                return False
        self.error_state.set("")
        return True

    def reset(self) -> None:
        with batch():
            self.value_state.set(self.initial)
            self.error_state.set("")
            self.touched.set(False)


class FormState:
    """Reactive controller managing fields, form-level errors, and async submission."""

    def __init__(
        self,
        fields: Mapping[str, tuple[Any, Sequence[Validator]] | FieldState | Any],
        *,
        form_validator: Callable[[dict[str, Any]], str | None] | None = None,
    ) -> None:
        self.fields: dict[str, FieldState] = {}
        for name, spec in fields.items():
            if isinstance(spec, FieldState):
                self.fields[name] = spec
            elif isinstance(spec, tuple) and len(spec) == 2 and isinstance(spec[1], Sequence):
                self.fields[name] = FieldState(name, spec[0], validators=spec[1])
            else:
                self.fields[name] = FieldState(name, spec)
        self._form_validator = form_validator
        self.form_error: State[str] = state("", name="form_error")
        self.submitting: State[bool] = state(False, name="form_submitting")
        self.submitted: State[bool] = state(False, name="form_submitted")

    def field(self, name: str) -> FieldState:
        return self.fields[name]

    def values(self) -> dict[str, Any]:
        return {name: fld.value_state.peek() for name, fld in self.fields.items()}

    def validate(self) -> bool:
        ok = True
        with batch():
            for fld in self.fields.values():
                fld.touched.set(True)
                if not fld.validate():
                    ok = False
            if ok and self._form_validator is not None:
                err = self._form_validator(self.values())
                if err:
                    self.form_error.set(err)
                    ok = False
                else:
                    self.form_error.set("")
            elif ok:
                self.form_error.set("")
        return ok

    async def submit(self, handler: Callable[[dict[str, Any]], Any]) -> bool:
        if not self.validate():
            return False
        self.submitting.set(True)
        self.form_error.set("")
        try:
            res = handler(self.values())
            if inspect.isawaitable(res):
                await res
            self.submitted.set(True)
            return True
        except Exception as exc:  # noqa: BLE001
            self.form_error.set(str(exc))
            return False
        finally:
            self.submitting.set(False)

    def reset(self) -> None:
        with batch():
            for fld in self.fields.values():
                fld.reset()
            self.form_error.set("")
            self.submitting.set(False)
            self.submitted.set(False)


def Form(
    *children: Any,
    on_submit: Callable[..., Any] | None = None,
    gap: str = "md",
    class_name: str | None = None,
    style: dict[str, str | int | float] | None = None,
    test_id: str | None = None,
    key: str | None = None,
) -> VNode:
    """Semantic `<form>` container handling `submit` cleanly in Python."""
    events: dict[str, Callable[..., Any]] = {}
    if on_submit is not None:
        events["submit"] = on_submit
    props: dict[str, Any] = {"gap": gap}
    if class_name is not None:
        props["class_name"] = class_name
    if style is not None:
        props["style"] = style
    if test_id is not None:
        props["test_id"] = test_id
    return VNode(type="Form", props=props, events=events, children=children, key=key)
