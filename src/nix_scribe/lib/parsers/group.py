from typing import Any


def parse_group(content: str) -> dict[str, dict[str, Any]]:
    """Parse ``/etc/group`` entries keyed by group name.

    Each entry maps to ``{"gid": int, "members": list[str]}``. Blank lines,
    comments, and malformed records are skipped.
    """
    groups: dict[str, dict[str, Any]] = {}
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(":")
        if len(parts) < 3:
            continue
        name = parts[0].strip()
        if not name:
            continue
        try:
            gid = int(parts[2].strip())
        except ValueError:
            continue
        members_raw = parts[3] if len(parts) > 3 else ""
        members = [m.strip() for m in members_raw.split(",") if m.strip()]
        groups[name] = {"gid": gid, "members": members}
    return groups
