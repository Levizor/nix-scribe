"""Format-pure parser for GnuPG configuration files (e.g. gpg-agent.conf)."""

from __future__ import annotations


def parse_gpg_conf(content: str) -> dict[str, str | None]:
    """Parse a GnuPG option file into a dict mapping option names to raw values.

    Bare flags (options with no argument) map to ``None``. GnuPG only treats
    lines whose first non-whitespace character is ``#`` as comments.
    """
    result: dict[str, str | None] = {}

    for line in content.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue

        parts = stripped.split(None, 1)
        key = parts[0]
        value = parts[1].strip() if len(parts) == 2 else None
        result[key] = value

    return result
