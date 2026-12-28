"""Parser for Limine bootloader configuration files.

Supports both modern ``limine.conf`` (v7+/8+, ``key: value`` assignments and
``/`` entry headers) and legacy ``limine.cfg`` (``KEY=VALUE`` assignments and
``:`` entry headers), plus ``resource():/path#hash`` URI parsing.
"""

from __future__ import annotations

import posixpath
import re
from typing import Any

_MODERN_ASSIGN_RE = re.compile(r"^([A-Za-z0-9_]+)\s*:\s*(.*)$")
_LEGACY_ASSIGN_RE = re.compile(r"^([A-Za-z0-9_]+)\s*=\s*(.*)$")
_MACRO_DEF_RE = re.compile(r"^\$\{[A-Za-z0-9_]+\}\s*=")
_URI_RE = re.compile(r"^([A-Za-z0-9_]+\([^)]*\))\s*:(.*)$")


def parse_limine_uri(raw: str) -> tuple[str, str] | None:
    """Parses a Limine resource URI such as ``boot():/splash.png#hash``.

    Returns ``(resource, path)`` with any trailing ``#blake2b`` hash stripped and
    leading slashes normalized to a single ``/``, or ``None`` if invalid.
    """
    text = raw.strip()
    if not text:
        return None
    text = text.split("#", 1)[0].strip()
    match = _URI_RE.match(text)
    if not match:
        return None
    resource = match.group(1).strip().lower()
    raw_path = match.group(2).strip()
    if not raw_path:
        return None
    # Reject traversal segments before normalizing so malformed URIs cannot escape root.
    if ".." in raw_path.split("/"):
        return None
    normalized = posixpath.normpath("/" + raw_path.lstrip("/"))
    if normalized == "/":
        return None
    return resource, normalized


def parse_limine_config(content: str, *, legacy: bool = False) -> dict[str, Any]:
    """Parses a Limine configuration file into global options and menu entries.

    Returns ``{"globals": dict[str, list[str]], "entries": list[dict[str, Any]],
    "legacy": bool}``. Keys are lowercased because Limine treats option names
    case-insensitively, and repeated keys (such as ``wallpaper``) preserve order.
    """
    globals_map: dict[str, list[str]] = {}
    entries: list[dict[str, Any]] = []
    current_entry: dict[str, Any] | None = None

    entry_prefix = ":" if legacy else "/"
    assign_re = _LEGACY_ASSIGN_RE if legacy else _MODERN_ASSIGN_RE

    for line in content.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue

        if _MACRO_DEF_RE.match(stripped):
            continue

        if stripped.startswith(entry_prefix):
            depth = len(stripped) - len(stripped.lstrip(entry_prefix))
            title = stripped[depth:].strip()
            current_entry = {"title": title, "depth": depth, "options": {}}
            entries.append(current_entry)
            continue

        match = assign_re.match(stripped)
        if not match:
            continue

        key = match.group(1).lower()
        value = match.group(2).strip()
        target = current_entry["options"] if current_entry is not None else globals_map
        target.setdefault(key, []).append(value)

    return {
        "globals": globals_map,
        "entries": entries,
        "legacy": legacy,
    }


def parse_limine_conf(content: str) -> dict[str, Any]:
    """Parses a modern Limine ``limine.conf`` file."""
    return parse_limine_config(content, legacy=False)


def parse_limine_cfg(content: str) -> dict[str, Any]:
    """Parses a legacy Limine ``limine.cfg`` file."""
    return parse_limine_config(content, legacy=True)
