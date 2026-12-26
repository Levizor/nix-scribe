"""Format-pure parsers for PostgreSQL configuration files.

Handles `postgresql.conf` / `postgresql.auto.conf` assignments, single-quoted
strings with `''` and backslash unescaping, unquoted booleans/numbers/units,
inline `#` comments, and `include` directives, plus comment/blank stripping for
`pg_hba.conf` and `pg_ident.conf`.
"""

import re
from typing import Any

from nix_scribe.lib.parsers.scalars import parse_bool, parse_number

INCLUDE_DIRECTIVES = frozenset({"include", "include_if_exists", "include_dir"})
# Only word booleans are treated as bools; unquoted 0/1 are often integer GUCs (e.g. statement_timeout = 0).
BOOLEAN_WORDS = frozenset({"on", "off", "true", "false", "yes", "no"})
KEY_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_.]*)(?:\s*=\s*|\s+)(.*)$")
HBA_INCLUDE_RE = re.compile(r"^(include|include_if_exists|include_dir)\s+(.+)$")

_ESCAPE_MAP = {
    "b": "\b",
    "f": "\f",
    "n": "\n",
    "r": "\r",
    "t": "\t",
    "'": "'",
    "\\": "\\",
}
_OCTAL_DIGITS = frozenset("01234567")


def _parse_single_quoted(text: str) -> str | None:
    if not text.startswith("'"):
        return None

    chars: list[str] = []
    idx = 1
    length = len(text)
    while idx < length:
        ch = text[idx]
        if ch == "'":
            if idx + 1 < length and text[idx + 1] == "'":
                chars.append("'")
                idx += 2
                continue
            trailing = text[idx + 1 :].lstrip()
            if trailing and not trailing.startswith("#"):
                return None
            return "".join(chars)
        if ch == "\\" and idx + 1 < length:
            nxt = text[idx + 1]
            if nxt in _ESCAPE_MAP:
                chars.append(_ESCAPE_MAP[nxt])
                idx += 2
                continue
            if nxt in _OCTAL_DIGITS:
                end = idx + 2
                while end < length and end < idx + 4 and text[end] in _OCTAL_DIGITS:
                    end += 1
                chars.append(chr(int(text[idx + 1 : end], 8)))
                idx = end
                continue
            # PostgreSQL strips the backslash for unrecognized escape sequences.
            chars.append(nxt)
            idx += 2
            continue
        chars.append(ch)
        idx += 1

    return None


def _strip_unquoted_comment(
    text: str,
    *,
    quote_char: str,
    backslash_escapes: bool = True,
) -> str:
    in_quote = False
    idx = 0
    length = len(text)
    while idx < length:
        ch = text[idx]
        if in_quote:
            if backslash_escapes and ch == "\\" and idx + 1 < length:
                idx += 2
                continue
            if ch == quote_char:
                if quote_char == "'" and idx + 1 < length and text[idx + 1] == "'":
                    idx += 2
                    continue
                in_quote = False
        else:
            if ch == quote_char:
                in_quote = True
            elif ch == "#":
                return text[:idx].strip()
        idx += 1
    return text.strip()


def _parse_value(raw_rhs: str) -> bool | int | float | str | None:
    rhs = raw_rhs.strip()
    if not rhs:
        return None

    if rhs.startswith("'"):
        return _parse_single_quoted(rhs)

    token = _strip_unquoted_comment(rhs, quote_char="'")
    # Unquoted postgresql.conf values must be a single token (spaces require single quotes).
    if not token or any(ch.isspace() for ch in token):
        return None

    lower = token.lower()
    if lower in BOOLEAN_WORDS:
        return parse_bool(lower)

    # PostgreSQL does not accept Python-style underscore numeric separators (e.g. 1_000).
    if "_" not in token:
        number = parse_number(token)
        if number is not None:
            return number

    return token


def parse_postgresql_config(content: str) -> dict[str, list[dict[str, Any]]]:
    """Parses postgresql.conf text into ordered setting and include entries."""
    entries: list[dict[str, Any]] = []

    for line in content.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue

        match = KEY_RE.match(stripped)
        if match is None:
            continue

        key = match.group(1).lower()
        value = _parse_value(match.group(2))
        if value is None:
            continue

        kind = key if key in INCLUDE_DIRECTIVES else "setting"
        entries.append(
            {
                "kind": kind,
                "key": key,
                "value": str(value) if kind != "setting" else value,
            }
        )

    return {"entries": entries}


def _join_continuations(content: str) -> list[str]:
    joined: list[str] = []
    current: list[str] = []
    for raw_line in content.splitlines():
        if raw_line.endswith("\\"):
            current.append(raw_line[:-1])
        else:
            current.append(raw_line)
            joined.append("".join(current))
            current = []
    if current:
        joined.append("".join(current))
    return joined


def _parse_double_quoted_token(text: str) -> str | None:
    if not text.startswith('"'):
        return None
    chars: list[str] = []
    idx = 1
    length = len(text)
    while idx < length:
        ch = text[idx]
        if ch == '"':
            if idx + 1 < length and text[idx + 1] == '"':
                chars.append('"')
                idx += 2
                continue
            if text[idx + 1 :].strip():
                return None
            return "".join(chars)
        chars.append(ch)
        idx += 1
    return None


def parse_pg_hba_include(line: str) -> tuple[str, str] | None:
    """Parses a PostgreSQL 16+ include directive from a pg_hba/pg_ident line."""
    match = HBA_INCLUDE_RE.match(line.strip())
    if match is None:
        return None
    kind = match.group(1)
    rhs = match.group(2).strip()
    if rhs.startswith('"'):
        target = _parse_double_quoted_token(rhs)
        return (kind, target) if target is not None else None
    if any(ch.isspace() for ch in rhs):
        return None
    return (kind, rhs)


def parse_pg_hba_lines(content: str) -> dict[str, list[str]]:
    """Parses pg_hba.conf or pg_ident.conf text, joining continuations and stripping comments."""
    lines: list[str] = []
    for raw_line in _join_continuations(content):
        # In pg_hba.conf/pg_ident.conf, backslash is not a quote escape.
        cleaned = _strip_unquoted_comment(
            raw_line, quote_char='"', backslash_escapes=False
        )
        if cleaned:
            lines.append(cleaned)
    return {"lines": lines}
