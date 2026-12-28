import re
import shlex

_ASSIGN_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)(\+?=)(.*)$")


def _strip_comment(line: str) -> str:
    in_single = False
    in_double = False
    for idx, ch in enumerate(line):
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double:
            return line[:idx]
    return line


def _split_tokens(raw: str) -> list[str]:
    try:
        return shlex.split(raw)
    except ValueError:
        return raw.split()


def parse_mkinitcpio(content: str) -> dict[str, list[str]]:
    """Parse array and string list assignments from mkinitcpio.conf."""
    result: dict[str, list[str]] = {}
    lines = content.splitlines()
    idx = 0

    while idx < len(lines):
        line = _strip_comment(lines[idx]).strip()
        idx += 1
        if not line:
            continue

        match = _ASSIGN_RE.match(line)
        if not match:
            continue

        key, op, rhs = match.group(1), match.group(2), match.group(3).strip()
        if rhs.startswith("("):
            body = rhs[1:]
            while ")" not in body and idx < len(lines):
                body += " " + _strip_comment(lines[idx]).strip()
                idx += 1
            body = body.split(")", 1)[0]
            tokens = _split_tokens(body)
        else:
            if len(rhs) >= 2 and (
                (rhs.startswith('"') and rhs.endswith('"'))
                or (rhs.startswith("'") and rhs.endswith("'"))
            ):
                rhs = rhs[1:-1]
            tokens = _split_tokens(rhs)

        if op == "+=":
            result.setdefault(key, []).extend(tokens)
        else:
            result[key] = tokens

    return result
