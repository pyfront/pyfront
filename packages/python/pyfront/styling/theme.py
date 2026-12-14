"""Design token themes and safe inline style validation."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

ThemeMode = Literal["light", "dark"]

_SAFE_CSS_PROP_RE = re.compile(r"^[a-zA-Z-][a-zA-Z0-9-]{0,63}$")
_UNSAFE_CSS_VALUE_RE = re.compile(
    r"(javascript:|expression\s*\(|behavior\s*:|@import|</style|data:\s*text/html)",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class Theme:
    """Application theme configuration using CSS custom properties."""

    mode: ThemeMode = "light"
    tokens: dict[str, str] = field(default_factory=dict)

    def validated_tokens(self) -> dict[str, str]:
        clean: dict[str, str] = {}
        for key, value in self.tokens.items():
            if not key.startswith("--") or not _SAFE_CSS_PROP_RE.match(key):
                raise ValueError(f"Theme token key must be a valid CSS custom property: {key!r}")
            if _UNSAFE_CSS_VALUE_RE.search(value):
                raise ValueError(f"Unsafe CSS value in theme token {key!r}")
            clean[key] = value
        return clean


def validate_inline_style(
    style: dict[str, str | int | float] | None,
) -> dict[str, str] | None:
    """Validate and normalize inline CSS properties to prevent style-based injection."""
    if style is None:
        return None
    if not isinstance(style, dict):
        raise TypeError("style must be a dict mapping CSS properties to string or numeric values.")
    clean: dict[str, str] = {}
    for prop, raw_val in style.items():
        if not isinstance(prop, str) or not _SAFE_CSS_PROP_RE.match(prop):
            raise ValueError(f"Invalid CSS property name: {prop!r}")
        str_val = str(raw_val)
        if _UNSAFE_CSS_VALUE_RE.search(str_val):
            raise ValueError(f"Unsafe CSS value for property {prop!r}")
        clean[prop] = str_val
    return clean
