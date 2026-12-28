"""Shared format-pure scalar parsing helpers for configuration values."""

from __future__ import annotations

import math
from typing import Any

MIN_PORT = 0
MAX_PORT = 65535

_TRUE_VALUES = frozenset({"true", "yes", "on", "1"})
_FALSE_VALUES = frozenset({"false", "no", "off", "0"})

__all__ = [
    "MAX_PORT",
    "MIN_PORT",
    "parse_bool",
    "parse_int",
    "parse_number",
    "parse_port",
    "parse_port_range",
]


def parse_bool(val: Any, default: bool | None = None) -> bool | None:
    """Parses a boolean value from common config boolean representations."""
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, str)):
        s = str(val).strip().lower()
        if s in _TRUE_VALUES:
            return True
        if s in _FALSE_VALUES:
            return False
    return default


def parse_port(raw: Any) -> int | None:
    """Parses a valid TCP/UDP port number (0..65535)."""
    return parse_int(raw, minimum=MIN_PORT, maximum=MAX_PORT)


def parse_port_range(raw: str, *, sep: str = "-") -> tuple[int, int] | None:
    """Parses a single port or inclusive range (e.g. '80' or '8000-8080')."""
    if sep in raw:
        start_s, end_s = raw.split(sep, 1)
        start = parse_port(start_s)
        end = parse_port(end_s)
    else:
        start = end = parse_port(raw)
    if start is None or end is None or start > end:
        return None
    return (start, end)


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
