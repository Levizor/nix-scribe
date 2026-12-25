"""Shared format-pure scalar parsing helpers for configuration values."""

from __future__ import annotations

import math
from typing import Any

from nix_scribe.lib.parsers.ini import parse_bool

__all__ = ["parse_bool", "parse_int", "parse_number"]


def parse_int(
    raw: Any,
    *,
    minimum: int | None = None,
    maximum: int | None = None,
) -> int | None:
    """Parses an integer from an int or string with optional inclusive bounds."""
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        value = raw
    elif isinstance(raw, str):
        text = raw.strip()
        if not text:
            return None
        try:
            value = int(text)
        except ValueError:
            return None
    else:
        return None

    if minimum is not None and value < minimum:
        return None
    if maximum is not None and value > maximum:
        return None
    return value


def parse_number(
    raw: Any,
    *,
    minimum: float | None = None,
    maximum: float | None = None,
    coerce_int: bool = False,
) -> int | float | None:
    """Parses a finite int or float with optional inclusive bounds and int coercion."""
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        value: int | float = raw
    elif isinstance(raw, float):
        if not math.isfinite(raw):
            return None
        value = raw
    elif isinstance(raw, str):
        text = raw.strip()
        if not text:
            return None
        try:
            value = int(text)
        except ValueError:
            try:
                parsed = float(text)
            except ValueError:
                return None
            if not math.isfinite(parsed):
                return None
            value = parsed
    else:
        return None

    if minimum is not None and value < minimum:
        return None
    if maximum is not None and value > maximum:
        return None
    if coerce_int and isinstance(value, float) and value.is_integer():
        return int(value)
    return value
