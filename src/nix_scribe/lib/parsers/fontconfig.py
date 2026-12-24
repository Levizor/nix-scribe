"""Format-pure parser for fontconfig XML configuration files."""

import xml.etree.ElementTree as ET
from typing import Any

_TRUE_VALUES = frozenset({"true", "t", "y", "yes", "on", "1"})
_FALSE_VALUES = frozenset({"false", "f", "n", "no", "off", "0"})
_GLOBAL_MATCH_TARGETS = frozenset({"", "font", "pattern"})


def _parse_bool(raw: str) -> bool | None:
    lower = raw.strip().lower()
    if lower in _TRUE_VALUES:
        return True
    if lower in _FALSE_VALUES:
        return False
    return None


def _parse_value_element(elem: ET.Element) -> bool | int | float | str | None:
    text = (elem.text or "").strip()
    if not text:
        return None
    if elem.tag == "bool":
        return _parse_bool(text)
    if elem.tag == "const":
        return text.lower()
    if elem.tag == "string":
        return text
    if elem.tag == "int":
        try:
            return int(text)
        except ValueError:
            return None
    if elem.tag == "double":
        try:
            return float(text)
        except ValueError:
            return None
    return None


def _extract_edit_value(edit: ET.Element) -> bool | int | float | str | None:
    for child in edit:
        value = _parse_value_element(child)
        if value is not None:
            return value
    return None


def _append_unique(target: list[str], items: list[str]) -> None:
    for item in items:
        if item not in target:
            target.append(item)


def _extract_families(container: ET.Element) -> list[str]:
    families: list[str] = []
    for child in container:
        if child.tag == "family":
            name = (child.text or "").strip()
            if name and name not in families:
                families.append(name)
    return families


def _parse_alias(elem: ET.Element, aliases: dict[str, dict[str, Any]]) -> None:
    families = _extract_families(elem)
    if not families:
        return

    binding = (elem.attrib.get("binding") or "").strip().lower()
    sections: dict[str, list[str]] = {}
    for section in ("prefer", "accept", "default"):
        found: list[str] = []
        for child in elem.findall(section):
            _append_unique(found, _extract_families(child))
        if found:
            sections[section] = found

    if not sections:
        return

    for family in families:
        entry = aliases.setdefault(family, {})
        if binding:
            entry["binding"] = binding
        for section, names in sections.items():
            existing = entry.setdefault(section, [])
            _append_unique(existing, names)


def _parse_match(elem: ET.Element, edits: dict[str, Any]) -> None:
    target = (elem.attrib.get("target") or "").strip().lower()
    if target not in _GLOBAL_MATCH_TARGETS:
        return
    # Skip conditional rules; <test> narrows the edit to specific fonts or sizes.
    if elem.find("test") is not None:
        return

    for edit in elem.findall("edit"):
        name = (edit.attrib.get("name") or "").strip().lower()
        if not name:
            continue
        value = _extract_edit_value(edit)
        if value is not None:
            edits[name] = value


def _parse_selectfont(elem: ET.Element, reject_patterns: list[dict[str, Any]]) -> None:
    for reject in elem.findall("rejectfont"):
        for pattern in reject.findall("pattern"):
            pat: dict[str, Any] = {}
            for patelt in pattern.findall("patelt"):
                name = (patelt.attrib.get("name") or "").strip().lower()
                if not name:
                    continue
                value = _extract_edit_value(patelt)
                if value is not None:
                    pat[name] = value
            if pat and pat not in reject_patterns:
                reject_patterns.append(pat)


def parse_fontconfig(content: str) -> dict[str, Any]:
    """Parse a fontconfig XML document into its schema fields.

    Returns a dictionary containing any non-empty subset of ``edits``,
    ``aliases``, and ``reject_patterns``. Malformed XML or non-``<fontconfig>``
    documents return an empty dictionary.
    """
    if not content or not content.strip():
        return {}

    try:
        root = ET.fromstring(content)
    except ET.ParseError:
        return {}

    if root.tag != "fontconfig":
        return {}

    edits: dict[str, Any] = {}
    aliases: dict[str, dict[str, Any]] = {}
    reject_patterns: list[dict[str, Any]] = []

    for child in root:
        if child.tag == "match":
            _parse_match(child, edits)
        elif child.tag == "alias":
            _parse_alias(child, aliases)
        elif child.tag == "selectfont":
            _parse_selectfont(child, reject_patterns)

    result: dict[str, Any] = {}
    if edits:
        result["edits"] = edits
    if aliases:
        result["aliases"] = aliases
    if reject_patterns:
        result["reject_patterns"] = reject_patterns
    return result
