"""Scan Sunshine game stream host presence across user systemd units and binaries.

Checks both the current upstream user unit (`app-dev.lizardbyte.app.Sunshine.service`)
and legacy/alias `sunshine.service`, plus the `sunshine` executable on standard target
binary paths. Emits `autoStart = false` when Sunshine is installed without a globally
enabled user unit. Omits `PortClaim` entries because upstream `services.sunshine.openFirewall`
defaults to `false`; per-user `settings`/`applications` under `~/.config/sunshine/` and
`capSysAdmin` file capabilities are not scanned here.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.sunshine import Sunshine

sunshine = Scanner("services.sunshine", phase=ScannerPhase.NORMAL)

USER_UNITS = (
    "app-dev.lizardbyte.app.Sunshine.service",
    "sunshine.service",
)


@sunshine.scanner()
def scan(context: SystemContext) -> Sunshine | None:
    user_systemctl = context.user_systemctl

    if any(user_systemctl.is_masked(unit) for unit in USER_UNITS):
        return None

    enabled = any(user_systemctl.is_enabled(unit) for unit in USER_UNITS)
    unit_exists = any(user_systemctl.exists(unit) for unit in USER_UNITS)
    has_binary = context.find_executable_path("sunshine") is not None

    if not enabled and not unit_exists and not has_binary:
        return None

    mod = Sunshine(enable=True)
    if not enabled:
        mod.autoStart = False
    return mod
