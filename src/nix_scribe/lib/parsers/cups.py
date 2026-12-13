import re
from typing import Any

_OPEN_TAG_RE = re.compile(r"^<([A-Za-z][A-Za-z0-9_-]*)(?:\s+(.*?))?>$")
_CLOSE_TAG_RE = re.compile(r"^</([A-Za-z][A-Za-z0-9_-]*)>$")


def parse_cups_config(content: str) -> dict[str, Any]:
    """Parses CUPS Apache-style config text into top-level directives and sections."""
    root: dict[str, Any] = {"directives": [], "sections": []}
    stack: list[dict[str, Any]] = [root]

    for line in content.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue

        close_match = _CLOSE_TAG_RE.match(stripped)
        if close_match:
            closing_type = close_match.group(1).lower()
            if len(stack) > 1 and stack[-1]["type"] == closing_type:
                stack.pop()
            continue

        open_match = _OPEN_TAG_RE.match(stripped)
        if open_match:
            section: dict[str, Any] = {
                "type": open_match.group(1).lower(),
                "arg": (open_match.group(2) or "").strip(),
                "directives": [],
                "sections": [],
            }
            stack[-1]["sections"].append(section)
            stack.append(section)
            continue

        parts = stripped.split(None, 1)
        name = parts[0].lower()
        value = parts[1].strip() if len(parts) > 1 else ""
        stack[-1]["directives"].append(
            {
                "name": name,
                "value": value,
                "raw": stripped,
            }
        )

    return root
