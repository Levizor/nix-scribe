import re
from typing import Any

_ASSIGNMENT_RE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*(\+?=)\s*(.*)$")
_INLINE_COMMENT_RE = re.compile(r"\s+#")


def _parse_value(raw: str) -> str:
    value = raw.strip()
    if not value:
        return ""

    quote = value[0]
    if quote in ('"', "'"):
        chars: list[str] = []
        idx = 1
        while idx < len(value):
            ch = value[idx]
            if (
                quote == '"'
                and ch == "\\"
                and idx + 1 < len(value)
                and value[idx + 1] in ('"', "\\")
            ):
                chars.append(value[idx + 1])
                idx += 2
                continue
            if ch == quote:
                return "".join(chars)
            chars.append(ch)
            idx += 1
        return "".join(chars).strip()

    if value.startswith("#"):
        return ""

    return _INLINE_COMMENT_RE.split(value, maxsplit=1)[0].strip()


def parse_tlp_config(content: str) -> dict[str, Any]:
    """Parses TLP config text into ordered assignment entries preserving '=' and '+='."""
    entries: list[dict[str, str]] = []

    for line in content.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue

        match = _ASSIGNMENT_RE.match(stripped)
        if not match:
            continue

        key, op, raw_value = match.groups()
        entries.append(
            {
                "key": key,
                "op": op,
                "value": _parse_value(raw_value),
            }
        )

    return {"entries": entries}
