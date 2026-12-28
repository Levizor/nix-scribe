"""Pure parser for Apple plist-style XML ``<dict>`` documents."""

import plistlib
from typing import Any


def parse_plist_dict(content: str) -> dict[str, Any]:
    """Parse a plist ``<plist><dict>...</dict></plist>`` or bare ``<dict>...</dict>``.

    Raises on malformed XML so ``ConfigReader`` can log the failing file path.
    """
    stripped = content.strip()
    if not stripped:
        return {}

    # plistlib requires a <plist> wrapper; wrap bare <dict> fragments used by some configs.
    xml_text = (
        f'<?xml version="1.0" encoding="UTF-8"?><plist version="1.0">{stripped}</plist>'
        if stripped.startswith("<dict")
        else stripped
    )
    parsed = plistlib.loads(xml_text.encode("utf-8"))
    return parsed if isinstance(parsed, dict) else {}
