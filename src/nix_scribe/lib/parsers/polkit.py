import re
from typing import Any

_JS_COMMENT_RE = re.compile(r"//[^\n]*|/\*[\s\S]*?\*/")
_COMMENT_OR_ADMIN_RULE_RE = re.compile(
    r"(?P<comment>//[^\n]*|/\*[\s\S]*?\*/)"
    r"|(?P<admin>polkit\.addAdminRule\s*\(\s*function\s*\([^)]*\)\s*\{\s*"
    r"return\s*\[(?P<items>[^\]]*)\]\s*;?\s*\}\s*\)\s*;?)"
)
_JS_STRING_LITERAL_RE = re.compile(r'"((?:[^"\\]|\\.)*)"|\'((?:[^\'\\]|\\.)*)\'')


def _parse_static_string_list(items_raw: str) -> list[str] | None:
    cleaned = _JS_COMMENT_RE.sub("", items_raw)
    identities: list[str] = []

    def _collect(match: re.Match[str]) -> str:
        val = match.group(1) if match.group(1) is not None else match.group(2)
        identities.append(val)
        return ""

    leftover = _JS_STRING_LITERAL_RE.sub(_collect, cleaned)
    if re.sub(r"[\s,]+", "", leftover):
        return None
    return identities


def parse_polkit_rules(content: str) -> dict[str, Any]:
    """Parses a polkit JavaScript .rules file into admin rules and remaining rules."""
    admin_rules: list[list[str]] = []
    remaining_parts: list[str] = []
    last_end = 0

    for match in _COMMENT_OR_ADMIN_RULE_RE.finditer(content):
        if match.group("admin") is None:
            continue

        identities = _parse_static_string_list(match.group("items"))
        if identities is None:
            continue

        remaining_parts.append(content[last_end : match.start()])
        last_end = match.end()
        if identities:
            admin_rules.append(identities)

    remaining_parts.append(content[last_end:])
    remaining = "".join(remaining_parts).strip()

    rules: list[str] = []
    if _JS_COMMENT_RE.sub("", remaining).strip():
        rules.append(remaining)

    return {
        "admin_rules": admin_rules,
        "rules": rules,
    }
