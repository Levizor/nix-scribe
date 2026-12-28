"""Shared format-pure text, comment, quote, and shell-token primitives."""

from __future__ import annotations

import shlex
from collections.abc import Iterator


def iter_active_lines(
    content: str,
    *,
    comment_prefixes: tuple[str, ...] = ("#",),
) -> Iterator[str]:
    """Yields stripped non-empty lines that do not start with a comment prefix."""
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith(comment_prefixes):
            continue
        yield line


def parse_lines(
    content: str,
    *,
    comment_prefixes: tuple[str, ...] = ("#",),
) -> list[str]:
    """Returns stripped active lines with blank and comment lines removed."""
    return list(iter_active_lines(content, comment_prefixes=comment_prefixes))


def join_continued_lines(
    content: str,
    *,
    comment_prefixes: tuple[str, ...] = ("#",),
) -> list[str]:
    """Joins backslash-continued logical lines while skipping blank and comment lines."""
    logical: list[str] = []
    pending = ""

    for raw_line in content.splitlines():
        stripped = raw_line.strip()
        if not pending and (not stripped or stripped.startswith(comment_prefixes)):
            continue
        if stripped.endswith("\\"):
            pending += stripped[:-1] + " "
        else:
            combined = (pending + stripped).strip()
            pending = ""
            if combined and not combined.startswith(comment_prefixes):
                logical.append(combined)

    if pending.strip():
        logical.append(pending.strip())
    return logical


def strip_inline_comment(value: str, *, comment_chars: str = "#") -> str:
    """Strips an unquoted trailing comment beginning with any character in comment_chars."""
    in_quote: str | None = None
    escaped = False
    for idx, ch in enumerate(value):
        if escaped:
            escaped = False
            continue
        if ch == "\\" and in_quote is not None:
            escaped = True
            continue
        if ch in ('"', "'"):
            if in_quote is None:
                in_quote = ch
            elif in_quote == ch:
                in_quote = None
            continue
        if ch in comment_chars and in_quote is None:
            return value[:idx].strip()
    return value.strip()


def strip_quotes(value: str) -> str:
    """Removes one matching pair of outer single or double quotes when present."""
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
        return value[1:-1]
    return value


def split_shell_tokens(raw: str) -> list[str]:
    """Splits shell-like arguments, falling back to whitespace splitting on unmatched quotes."""
    try:
        return shlex.split(raw)
    except ValueError:
        return raw.split()
