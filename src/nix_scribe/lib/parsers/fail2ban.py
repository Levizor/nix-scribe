"""Format-pure parser for Fail2ban INI configuration files."""

import re

from nix_scribe.lib.parsers.scalars import parse_number

_SECTION_RE = re.compile(r"^\[([^\]]+)\]\s*$")
_INLINE_COMMENT_RE = re.compile(r"[ \t]+;.*$")
_DELIMITER_RE = re.compile(r"[=:]")
_LIST_SEP_RE = re.compile(r"[\s,]+")


def _strip_inline_comment(line: str) -> str:
    # Fail2ban only treats ';' as an inline comment after horizontal whitespace.
    return _INLINE_COMMENT_RE.sub("", line).rstrip()


def parse_fail2ban_ini(content: str) -> dict[str, dict[str, str]]:
    """Parse Fail2ban INI syntax into ``{section: {key: raw_value}}``.

    Preserves ``[DEFAULT]`` as its own section without propagating its keys into
    other sections, leaves ``%(...)s`` interpolations untouched, joins indented
    multiline continuations with newlines, and preserves key/section case.
    """
    sections: dict[str, dict[str, str]] = {}
    current_section: dict[str, str] | None = None
    current_key: str | None = None

    for raw_line in content.splitlines():
        if not raw_line.strip():
            continue

        stripped = raw_line.lstrip()
        if stripped.startswith(("#", ";")):
            continue

        if (
            raw_line[0] in (" ", "\t")
            and current_section is not None
            and current_key is not None
        ):
            continuation = _strip_inline_comment(stripped)
            if continuation:
                prev = current_section[current_key]
                current_section[current_key] = (
                    f"{prev}\n{continuation}" if prev else continuation
                )
            continue

        cleaned = _strip_inline_comment(raw_line.strip())
        section_match = _SECTION_RE.match(cleaned)
        if section_match:
            section_name = section_match.group(1).strip()
            current_section = (
                sections.setdefault(section_name, {}) if section_name else None
            )
            current_key = None
            continue

        if current_section is None:
            continue

        delim_match = _DELIMITER_RE.search(cleaned)
        if not delim_match:
            continue

        key = cleaned[: delim_match.start()].strip()
        value = cleaned[delim_match.end() :].strip()
        if not key:
            continue

        current_section[key] = value
        current_key = key

    return sections


def split_fail2ban_list(raw: str) -> list[str]:
    """Split a whitespace- and/or comma-separated Fail2ban list value."""
    return [item for item in _LIST_SEP_RE.split(raw.strip()) if item]


def coerce_fail2ban_atom(raw: str) -> bool | int | float | str:
    """Coerce a Fail2ban INI scalar string into a typed INI atom."""
    lowered = raw.strip().lower()
    if lowered == "true":
        return True
    if lowered == "false":
        return False
    number = parse_number(raw)
    if number is not None:
        return number
    return raw
