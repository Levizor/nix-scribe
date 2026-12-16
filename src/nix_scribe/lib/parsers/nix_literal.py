"""Format-pure parser for simple static Nix literals from options.json."""

from __future__ import annotations

import math
import re
from typing import Any

_INT_RE = re.compile(r"-?\d+")
_FLOAT_RE = re.compile(r"-?(?:(?:\d+\.\d*|\.\d+)(?:[eE][+-]?\d+)?|\d+[eE][+-]?\d+)")
_NIX_STORE_PREFIX = "/nix/store/"

_ESCAPE_MAP = {
    "n": "\n",
    "r": "\r",
    "t": "\t",
    '"': '"',
    "\\": "\\",
    "$": "$",
}


def _parse_double_quoted(text: str, start: int) -> tuple[bool, str | None, int]:
    """Parses a Nix double-quoted string starting at index ``start``.

    Returns ``(ok, value, next_index)``. Rejects unescaped ``${`` interpolation
    and strings containing ``/nix/store/``.
    """
    n = len(text)
    if start >= n or text[start] != '"':
        return False, None, start

    out: list[str] = []
    i = start + 1
    while i < n:
        ch = text[i]
        if ch == "\\":
            if i + 1 >= n:
                return False, None, start
            nxt = text[i + 1]
            out.append(_ESCAPE_MAP.get(nxt, nxt))
            i += 2
            continue
        if ch == "$" and i + 1 < n and text[i + 1] == "{":
            return False, None, start
        if ch == '"':
            value = "".join(out)
            if _NIX_STORE_PREFIX in value:
                return False, None, start
            return True, value, i + 1
        out.append(ch)
        i += 1

    return False, None, start


def _parse_scalar_token(token: str) -> tuple[bool, Any]:
    """Parses a non-string scalar Nix literal token (bool, int, or float)."""
    if token == "true":
        return True, True
    if token == "false":
        return True, False
    if _INT_RE.fullmatch(token):
        return True, int(token)
    if _FLOAT_RE.fullmatch(token):
        value = float(token)
        if math.isfinite(value):
            return True, value
    return False, None


def _parse_flat_list(inner: str) -> tuple[bool, list[Any] | None]:
    """Parses the body of a Nix list containing only whitespace-separated scalar literals."""
    items: list[Any] = []
    i = 0
    n = len(inner)

    while i < n:
        while i < n and inner[i].isspace():
            i += 1
        if i >= n:
            break

        if inner[i] == '"':
            ok, value, next_i = _parse_double_quoted(inner, i)
            if not ok:
                return False, None
            # Reject adjacent non-whitespace like `"a"+"b"` or `"a"b`
            if next_i < n and not inner[next_i].isspace():
                return False, None
            items.append(value)
            i = next_i
            continue

        start = i
        while i < n and not inner[i].isspace():
            i += 1
        token = inner[start:i]
        ok, value = _parse_scalar_token(token)
        if not ok:
            return False, None
        items.append(value)

    if not items:
        return False, None
    return True, items


def parse_nix_literal(text: str) -> tuple[bool, Any]:
    """Parses a simple static Nix literal from options.json expression text.

    Returns ``(True, value)`` for booleans, ints, floats, double-quoted strings
    without interpolation or store paths, and non-empty flat lists of those
    scalars. Returns ``(False, None)`` for ``null``, empty lists/attrsets,
    attrsets, multiline ``''...''`` strings, identifiers, or expressions.
    """
    stripped = text.strip()
    if not stripped:
        return False, None

    if stripped[0] == '"':
        ok, value, end = _parse_double_quoted(stripped, 0)
        if ok and end == len(stripped):
            return True, value
        return False, None

    if stripped[0] == "[" and stripped[-1] == "]":
        ok, items = _parse_flat_list(stripped[1:-1])
        if ok:
            return True, items
        return False, None

    return _parse_scalar_token(stripped)
