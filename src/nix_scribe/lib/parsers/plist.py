"""Pure parser for Apple plist-style XML ``<dict>`` documents."""

import logging
import xml.etree.ElementTree as ET
from typing import Any

logger = logging.getLogger(__name__)


def _parse_value(elem: ET.Element) -> Any:
    tag = elem.tag
    if tag == "string":
        return elem.text or ""
    if tag == "integer":
        text = (elem.text or "").strip()
        try:
            return int(text)
        except ValueError:
            return None
    if tag == "real":
        text = (elem.text or "").strip()
        try:
            return float(text)
        except ValueError:
            return None
    if tag == "true":
        return True
    if tag == "false":
        return False
    if tag == "array":
        return [_parse_value(child) for child in elem]
    if tag == "dict":
        return _parse_dict_element(elem)
    return elem.text or ""


def _parse_dict_element(elem: ET.Element) -> dict[str, Any]:
    result: dict[str, Any] = {}
    children = list(elem)
    idx = 0
    while idx + 1 < len(children):
        key_elem = children[idx]
        val_elem = children[idx + 1]
        if key_elem.tag != "key":
            idx += 1
            continue
        key = (key_elem.text or "").strip()
        if key:
            result[key] = _parse_value(val_elem)
        idx += 2
    return result


def parse_plist_dict(content: str) -> dict[str, Any]:
    """Parse a plist ``<plist><dict>...</dict></plist>`` or bare ``<dict>...</dict>``."""
    stripped = content.strip()
    if not stripped:
        return {}

    try:
        root = ET.fromstring(stripped)
    except ET.ParseError as exc:
        logger.warning("Failed to parse plist XML: %s", exc)
        return {}

    if root.tag == "plist":
        dict_elem = root.find("dict")
        if dict_elem is None:
            return {}
        return _parse_dict_element(dict_elem)

    if root.tag == "dict":
        return _parse_dict_element(root)

    return {}
