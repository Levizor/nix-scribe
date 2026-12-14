"""Scan system timezone and hardware clock mode into NixOS `time`.

Reads `/etc/localtime` symlinks across Ubuntu, Fedora, and Arch with fallback to
Debian/Ubuntu `/etc/timezone`, and checks `/etc/adjtime` for local-time RTC mode.
"""

import logging

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.time import (
    parse_adjtime,
    parse_localtime_target,
    parse_timezone_file,
)
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.time.time import Time

logger = logging.getLogger(__name__)

time = Scanner("time", phase=ScannerPhase.NORMAL)

LOCALTIME_PATH = "/etc/localtime"
TIMEZONE_PATH = "/etc/timezone"
ADJTIME_PATH = "/etc/adjtime"


def _detect_timezone(context: SystemContext) -> str | None:
    if context.is_symlink(LOCALTIME_PATH):
        # Check the direct link first so zone aliases keep their configured name before following chained symlinks.
        direct_target = context.readlink(LOCALTIME_PATH)
        if direct_target:
            tz = parse_localtime_target(direct_target)
            if tz is not None:
                return tz

        resolved_target = context.readlink(LOCALTIME_PATH, recursive=True)
        if resolved_target:
            tz = parse_localtime_target(resolved_target)
            if tz is not None:
                return tz

    if context.path_exists(TIMEZONE_PATH):
        try:
            content = context.read_file(TIMEZONE_PATH)
            tz = parse_timezone_file(content)
            if tz is not None:
                return tz
        except (OSError, UnicodeDecodeError) as e:
            logger.warning("Failed to read %s: %s", TIMEZONE_PATH, e)

    return None


def _detect_hardware_clock_in_local_time(context: SystemContext) -> bool:
    if not context.path_exists(ADJTIME_PATH):
        return False

    try:
        content = context.read_file(ADJTIME_PATH)
    except (OSError, UnicodeDecodeError) as e:
        logger.warning("Failed to read %s: %s", ADJTIME_PATH, e)
        return False

    return parse_adjtime(content) == "LOCAL"


@time.scanner()
def scan(context: SystemContext) -> Time | None:
    timezone = _detect_timezone(context)
    hw_clock_local = _detect_hardware_clock_in_local_time(context)

    if timezone is None and not hw_clock_local:
        return None

    mod = Time()
    if timezone is not None:
        mod.timeZone = timezone
    if hw_clock_local:
        mod.hardwareClockInLocalTime = True

    return mod
