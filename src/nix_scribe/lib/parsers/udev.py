import re

_TOKEN_RE = re.compile(r'([A-Za-z0-9_]+(?:\{[^}]*\})?)\s*(==|!=|\+=|:=|=)\s*"([^"]*)"')


def parse_udev_rules(content: str) -> dict[str, list[str]]:
    """Parse udev rules content into logical rule lines.

    Joins backslash-continued lines and strips blank lines and comments.
    Returns ``{"rules": [...]}``.
    """
    rules: list[str] = []
    buf = ""
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not buf and (not line or line.startswith("#")):
            continue
        if line.endswith("\\"):
            buf += line[:-1]
            continue
        rules.append(buf + line)
        buf = ""
    if buf:
        rules.append(buf)
    return {"rules": rules}


def parse_udev_rule_tokens(rule: str) -> list[tuple[str, str, str]]:
    """Extract ``(key, operator, value)`` tokens from a single udev rule line."""
    return [(key, op, value) for key, op, value in _TOKEN_RE.findall(rule)]
