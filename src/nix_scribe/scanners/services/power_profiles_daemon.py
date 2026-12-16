"""Scan power-profiles-daemon presence via `power-profiles-daemon.service`.

Checks unit presence rather than `is_enabled` because the daemon is D-Bus activated
on Fedora and Arch (and enabled by postinst on Ubuntu). Yields when conflicting power
daemons (`tlp`, `auto-cpufreq`) are enabled to satisfy NixOS module assertions.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.power_profiles_daemon import PowerProfilesDaemon

power_profiles_daemon = Scanner(
    "services.power-profiles-daemon", phase=ScannerPhase.NORMAL
)

PPD_UNIT = "power-profiles-daemon.service"
CONFLICTING_POWER_UNITS = (
    "tlp.service",
    "tlp-pd.service",
    "auto-cpufreq.service",
)


@power_profiles_daemon.scanner()
def scan(context: SystemContext) -> PowerProfilesDaemon | None:
    if not context.systemctl.exists(PPD_UNIT):
        return None

    # NixOS asserts services.power-profiles-daemon cannot be enabled alongside tlp or auto-cpufreq.
    if any(context.systemctl.is_enabled(unit) for unit in CONFLICTING_POWER_UNITS):
        return None

    return PowerProfilesDaemon(enable=True)
