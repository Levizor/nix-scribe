import re

from nix_scribe.lib.parsers.text import (
    split_shell_tokens,
    strip_inline_comment,
    strip_quotes,
)

_ASSIGN_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)(\+?=)(.*)$")


def parse_mkinitcpio(content: str) -> dict[str, list[str]]:
    """Parse array and string list assignments from mkinitcpio.conf."""
    result: dict[str, list[str]] = {}
    lines = content.splitlines()
    idx = 0

    while idx < len(lines):
        line = strip_inline_comment(lines[idx])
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
                body += " " + strip_inline_comment(lines[idx])
                idx += 1
            body = body.split(")", 1)[0]
            tokens = split_shell_tokens(body)
        else:
            tokens = split_shell_tokens(strip_quotes(rhs))

        if op == "+=":
            result.setdefault(key, []).extend(tokens)
        else:
            result[key] = tokens

    return result
