import posixpath
from typing import Literal

LOCALTIME_DIR = "/etc"
ZONEINFO_MARKER = "/zoneinfo/"
NON_TIMEZONE_DIRS = frozenset({"posix", "right"})

AdjtimeMode = Literal["LOCAL", "UTC"]


def is_valid_timezone(value: str) -> bool:
    """Returns True if value is a valid IANA timezone identifier."""
    if not value or any(ch.isspace() for ch in value):
        return False
    parts = value.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return False
    return value not in NON_TIMEZONE_DIRS


def parse_localtime_target(target: str) -> str | None:
    """Extracts an IANA timezone name from an /etc/localtime symlink target."""
    if not target:
        return None

    normalized = posixpath.normpath(
        target if target.startswith("/") else posixpath.join(LOCALTIME_DIR, target)
    )
    if ZONEINFO_MARKER not in normalized:
        return None

    tz = normalized.rsplit(ZONEINFO_MARKER, 1)[1].strip("/")
    if tz.startswith("posix/"):
        tz = tz.removeprefix("posix/")

    return tz if is_valid_timezone(tz) else None


def parse_timezone_file(content: str) -> str | None:
    """Parses a plain-text /etc/timezone file and returns the timezone name."""
    for raw_line in content.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        return line if is_valid_timezone(line) else None
    return None


def parse_adjtime(content: str) -> AdjtimeMode | None:
    """Parses /etc/adjtime and returns the hardware clock mode ('LOCAL' or 'UTC'), or None."""
    lines = content.splitlines()
    if len(lines) < 3:
        return None

    mode = lines[2].strip()
    if mode == "LOCAL":
        return "LOCAL"
    if mode == "UTC":
        return "UTC"
    return None
