"""Scan power-profiles-daemon presence via `power-profiles-daemon.service`.

Checks unit presence rather than `is_enabled` because the daemon is D-Bus activated
on Fedora and Arch (and enabled by postinst on Ubuntu). Emits `enable = false` when
conflicting power daemons (`tlp`, `auto-cpufreq`) are enabled so desktop modules
that set `services.power-profiles-daemon.enable = mkDefault true` do not trip
NixOS assertions.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.scanner import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.power_profiles_daemon import PowerProfilesDaemon

UNIT_NAME = "power-profiles-daemon.service"
CONFLICT_UNITS = ("tlp.service", "tlp-pd.service", "auto-cpufreq.service")

power_profiles_daemon = Scanner(
    "services.power-profiles-daemon",
    phase=ScannerPhase.NORMAL,
)


@power_profiles_daemon.scanner()
def scan(context: SystemContext) -> PowerProfilesDaemon | None:
    # GNOME/Plasma6/Cinnamon/Pantheon/Noctalia set mkDefault true, so returning None
    # lets that default win and fail NixOS assertions against tlp or auto-cpufreq.
    if any(context.systemctl.is_enabled(u) for u in CONFLICT_UNITS):
        return PowerProfilesDaemon(enable=False)

    if context.systemctl.is_masked(UNIT_NAME):
        return None

    if not context.systemctl.exists(UNIT_NAME):
        return None

    return PowerProfilesDaemon(enable=True)
