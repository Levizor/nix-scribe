"""Parsers for libvirt `.conf` files and QEMU `/etc/qemu/bridge.conf`."""

import re

_ASSIGN_RE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.+?)\s*$")


def _strip_inline_comment(value: str) -> str:
    """Strips an unquoted trailing `#` comment from a libvirt config value."""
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
        if ch == "#" and in_quote is None:
            return value[:idx].strip()
    return value.strip()


def parse_libvirt_conf(content: str) -> dict[str, str]:
    """Parses simple single-line `key = value` assignments in libvirt `.conf` files."""
    result: dict[str, str] = {}
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        match = _ASSIGN_RE.match(line)
        if not match:
            continue
        key = match.group(1)
        value = _strip_inline_comment(match.group(2))
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
            value = value[1:-1]
        result[key] = value
    return result


def parse_qemu_bridge_conf(content: str) -> dict[str, list[str]]:
    """Parses `/etc/qemu/bridge.conf` directives (`allow`, `deny`, `include`)."""
    result: dict[str, list[str]] = {}
    for raw_line in content.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        parts = line.split(None, 1)
        if len(parts) != 2:
            continue
        directive = parts[0].strip().lower()
        value = parts[1].strip()
        if directive in ("allow", "deny", "include") and value:
            result.setdefault(directive, []).append(value)
    return result
