import re
from typing import Any

from nix_scribe.lib.parsers.text import (
    iter_active_lines,
    strip_inline_comment,
    strip_quotes,
)


def parse_kv(content: str, *, strip_inline_comments: bool = False) -> dict[str, Any]:
    """
    Parses a simple key-value configuration file (e.g., /etc/default/grub).
    Supports shell-style assignments: KEY=VALUE or KEY="VALUE"
    """
    result = {}
    pattern = re.compile(r"^\s*([A-Za-z0-9_.-]+)\s*=\s*(.*)\s*$")

    for line in iter_active_lines(content, comment_prefixes=("#", ";")):
        match = pattern.match(line)
        if match:
            key = match.group(1)
            value = match.group(2)
            if strip_inline_comments:
                value = strip_inline_comment(value)
            result[key] = strip_quotes(value)

    return result


def is_truthy(value: Any) -> bool:
    """
    Returns True if value represents a truthy config state (e.g. True, 1, "1", "true", "yes", "on").
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.lower().strip() in ("1", "true", "yes", "on")
    return False


def parse_space_kv(
    content: str,
    *,
    allow_bare_keys: bool = False,
    comment_prefixes: tuple[str, ...] = ("#", ";"),
) -> dict[str, Any]:
    """Parses whitespace-delimited key-value config files (e.g. loader.conf, gpg-agent.conf).

    When allow_bare_keys is True, options without a value map to None.
    """
    result: dict[str, Any] = {}
    for line in iter_active_lines(content, comment_prefixes=comment_prefixes):
        parts = line.split(None, 1)
        if len(parts) == 2:
            key = parts[0].strip()
            result[key] = strip_quotes(parts[1].strip())
        elif allow_bare_keys:
            result[parts[0].strip()] = None

    return result
