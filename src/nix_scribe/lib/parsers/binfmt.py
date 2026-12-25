"""Parser for systemd binfmt.d(5) registration files."""

from typing import Any


def parse_binfmt(content: str) -> dict[str, dict[str, Any]]:
    """Parse ``binfmt.d`` registration lines into a mapping keyed by name.

    Each non-comment line uses its first character as the field delimiter:
    ``:name:type:offset:magic:mask:interpreter:flags``.
    """
    registrations: dict[str, dict[str, Any]] = {}
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith(("#", ";")):
            continue

        delimiter = line[0]
        if delimiter.isalnum() or delimiter.isspace():
            continue
        parts = line.split(delimiter)
        if len(parts) < 7 or not parts[1] or parts[2] not in ("M", "E"):
            continue

        name = parts[1]
        registrations[name] = {
            "type": parts[2],
            "offset": parts[3],
            "magic": parts[4],
            "mask": parts[5],
            "interpreter": parts[6],
            "flags": parts[7] if len(parts) > 7 else "",
        }
    return registrations
