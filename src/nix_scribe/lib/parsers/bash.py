"""Format-pure parser for system bashrc files and drop-ins."""

import re
from dataclasses import dataclass

_ALIAS_RE = re.compile(r'^\s*alias(?:\s+--)?\s+([^=\s]+)=(?:([\'"])(.*?)\2|([^\s]+))')
_SOURCE_RE = re.compile(
    r'(?:^|[;&|]|\bthen|\belse)\s*(?:\.|source)\s+(?:([\'"])([^\'"]+)\1|([^\s;&|#]+))'
)
_DISABLE_COMPLETION_RE = re.compile(
    r"(?:^|[;&|]|\bthen|\belse)\s*shopt\s+-[a-zA-Z]*u[a-zA-Z]*\s+progcomp\b"
)
_ENABLE_COMPLETION_RE = re.compile(
    r"(?:^|[;&|]|\bthen|\belse)\s*shopt\s+-[a-zA-Z]*s[a-zA-Z]*\s+progcomp\b"
)


@dataclass(frozen=True, slots=True)
class BashRcData:
    aliases: dict[str, str]
    sourced: tuple[str, ...]
    completion_disabled: bool | None


def strip_shell_comment(line: str) -> str:
    """Removes unquoted shell comments preceded by start-of-line, whitespace, or control operators."""
    quote: str | None = None
    escaped = False
    for idx, ch in enumerate(line):
        if escaped:
            escaped = False
            continue
        if ch == "\\" and quote != "'":
            escaped = True
            continue
        if quote is not None:
            if ch == quote:
                quote = None
            continue
        if ch in ("'", '"'):
            quote = ch
        elif ch == "#" and (
            idx == 0 or line[idx - 1].isspace() or line[idx - 1] in ";&|"
        ):
            return line[:idx].strip()
    return line.strip()


def parse_bashrc(content: str) -> BashRcData:
    """Extracts aliases, sourced paths, and explicit `shopt progcomp` state from bashrc content."""
    aliases: dict[str, str] = {}
    sourced: list[str] = []
    completion_disabled: bool | None = None

    for raw_line in content.splitlines():
        line = strip_shell_comment(raw_line)
        if not line:
            continue

        alias_match = _ALIAS_RE.match(line)
        if alias_match:
            name, _, quoted_val, unquoted_val = alias_match.groups()
            aliases[name] = quoted_val if quoted_val is not None else unquoted_val

        if _DISABLE_COMPLETION_RE.search(line):
            completion_disabled = True
        elif _ENABLE_COMPLETION_RE.search(line):
            completion_disabled = False

        for match in _SOURCE_RE.finditer(line):
            sourced.append(match.group(2) or match.group(3))

    return BashRcData(
        aliases=aliases,
        sourced=tuple(sourced),
        completion_disabled=completion_disabled,
    )
