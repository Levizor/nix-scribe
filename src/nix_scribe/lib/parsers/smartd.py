"""Format-pure parser for smartd.conf files."""

from typing import Any


def _logical_lines(content: str) -> list[str]:
    """Join backslash-continued lines and strip comments and whitespace."""
    lines: list[str] = []
    current = ""

    for raw_line in content.splitlines():
        line = raw_line.split("#", 1)[0].rstrip()
        if line.endswith("\\"):
            current += line[:-1] + " "
            continue
        combined = (current + line).strip()
        current = ""
        if combined:
            lines.append(combined)

    if current.strip():
        lines.append(current.strip())

    return lines


def parse_smartd_conf(content: str) -> dict[str, Any]:
    """Parse smartd.conf text into DEFAULT, DEVICESCAN, and explicit device directives."""
    default: list[str] | None = None
    devicescan: list[str] | None = None
    devices: list[dict[str, Any]] = []

    for line in _logical_lines(content):
        tokens = line.split()
        head = tokens[0]
        args = tokens[1:]

        if head == "DEFAULT":
            default = args
        elif head == "DEVICESCAN":
            devicescan = args
            # smartd ignores all remaining lines after DEVICESCAN (man 5 smartd.conf).
            break
        else:
            devices.append({"device": head, "options": args})

    return {
        "default": default,
        "devicescan": devicescan,
        "devices": devices,
    }


def strip_smartd_mail_options(tokens: list[str]) -> list[str]:
    """Remove -m <addr> and -M <type|exec cmd> notification directives from a token list."""
    result: list[str] = []
    i = 0
    while i < len(tokens):
        token = tokens[i]
        if token == "-m":
            i += 2
            continue
        if token == "-M":
            if i + 1 < len(tokens) and tokens[i + 1] == "exec":
                i += 3
            else:
                i += 2
            continue
        result.append(token)
        i += 1
    return result
