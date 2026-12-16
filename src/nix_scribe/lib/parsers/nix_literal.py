"""Format-pure parser for simple static Nix literals from options.json."""

from __future__ import annotations

import math
import re

type NixLiteral = bool | int | float | str | list[bool | int | float | str]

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


def _parse_double_quoted(text: str, start: int) -> tuple[str | None, int]:
    """Parses a Nix double-quoted string starting at index ``start``.

    Returns ``(value, next_index)``, or ``(None, start)`` on failure. Rejects
    unescaped ``${`` interpolation and strings containing ``/nix/store/``.
    """
    n = len(text)
    if start >= n or text[start] != '"':
        return None, start

    out: list[str] = []
    i = start + 1
    while i < n:
        ch = text[i]
        if ch == "\\":
            if i + 1 >= n:
                return None, start
            nxt = text[i + 1]
            out.append(_ESCAPE_MAP.get(nxt, nxt))
            i += 2
            continue
        if ch == "$" and i + 1 < n and text[i + 1] == "{":
            return None, start
        if ch == '"':
            value = "".join(out)
            if _NIX_STORE_PREFIX in value:
                return None, start
            return value, i + 1
        out.append(ch)
        i += 1

    return None, start


def _parse_scalar_token(token: str) -> bool | int | float | None:
    """Parses a non-string scalar Nix literal token (bool, int, or float)."""
    if token == "true":
        return True
    if token == "false":
        return False
    if _INT_RE.fullmatch(token):
        return int(token)
    if _FLOAT_RE.fullmatch(token):
        value = float(token)
        if math.isfinite(value):
            return value
    return None


def _parse_flat_list(inner: str) -> list[bool | int | float | str] | None:
    """Parses the body of a Nix list containing only whitespace-separated scalar literals."""
    items: list[bool | int | float | str] = []
    i = 0
    n = len(inner)

    while i < n:
        while i < n and inner[i].isspace():
            i += 1
        if i >= n:
            break

        if inner[i] == '"':
            value, next_i = _parse_double_quoted(inner, i)
            if value is None:
                return None
            # Reject adjacent non-whitespace like `"a"+"b"` or `"a"b`
            if next_i < n and not inner[next_i].isspace():
                return None
            items.append(value)
            i = next_i
            continue

        start = i
        while i < n and not inner[i].isspace():
            i += 1
        token = inner[start:i]
        scalar = _parse_scalar_token(token)
        if scalar is None:
            return None
        items.append(scalar)

    return items or None


def parse_nix_literal(text: str) -> NixLiteral | None:
    """Parses a simple static Nix literal from options.json expression text.

    Returns the parsed value for booleans, ints, floats, double-quoted strings
    without interpolation or store paths, and non-empty flat lists of those
    scalars. Returns ``None`` for ``null``, empty lists/attrsets, attrsets,
    multiline ``''...''`` strings, identifiers, or expressions.
    """
    stripped = text.strip()
    if not stripped:
        return None

    if stripped[0] == '"':
        value, end = _parse_double_quoted(stripped, 0)
        return value if value is not None and end == len(stripped) else None

    if stripped[0] == "[" and stripped[-1] == "]":
        return _parse_flat_list(stripped[1:-1])

    return _parse_scalar_token(stripped)
