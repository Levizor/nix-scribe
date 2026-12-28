"""Scan power-profiles-daemon presence via `power-profiles-daemon.service`.

Checks unit presence rather than `is_enabled` because the daemon is D-Bus activated
on Fedora and Arch (and enabled by postinst on Ubuntu). Yields when conflicting power
daemons (`tlp`, `auto-cpufreq`) are enabled to satisfy NixOS module assertions.
"""

from nix_scribe.lib.registry import presence_scanner
from nix_scribe.modules.nixos.services.power_profiles_daemon import PowerProfilesDaemon

# NixOS asserts services.power-profiles-daemon cannot be enabled alongside tlp or auto-cpufreq.
power_profiles_daemon = presence_scanner(
    "services.power-profiles-daemon",
    PowerProfilesDaemon,
    units=("power-profiles-daemon.service",),
    unit_mode="exists",
    conflict_units=("tlp.service", "tlp-pd.service", "auto-cpufreq.service"),
)
