"""Scan Mullvad VPN daemon, early-boot blocking, exclude wrapper, and GUI presence.

Reads systemd enablement for `mullvad-daemon.service` and
`mullvad-early-boot-blocking.service` (Arch `mullvad-vpn-daemon` and upstream
`.deb`/`.rpm` packages). Detects `mullvad-exclude` via `PATH` and the GUI across
Arch (`/usr/bin/mullvad-vpn`) and upstream `.deb`/`.rpm` layouts
(`/opt/Mullvad VPN/mullvad-gui`, `/usr/share/applications/mullvad-vpn.desktop`).
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.mullvad_vpn import MullvadVpn

mullvad_vpn = Scanner("services.mullvad_vpn", phase=ScannerPhase.NORMAL)

DAEMON_UNIT = "mullvad-daemon.service"
EARLY_BOOT_UNIT = "mullvad-early-boot-blocking.service"

EXCLUDE_BINARY = "mullvad-exclude"
GUI_BINARIES = ("mullvad-vpn", "mullvad-gui")
GUI_PATHS = [
    "/opt/Mullvad VPN/mullvad-gui",
    "/usr/share/applications/mullvad-vpn.desktop",
]


@mullvad_vpn.scanner()
def scan(context: SystemContext) -> MullvadVpn | None:
    if not context.systemctl.is_enabled(DAEMON_UNIT):
        return None

    has_exclude = context.find_executable_path(EXCLUDE_BINARY) is not None
    has_gui = any(
        context.find_executable_path(name) is not None for name in GUI_BINARIES
    ) or any(context.path_exists(path) for path in GUI_PATHS)

    mod = MullvadVpn(enable=True)
    mod.enableEarlyBootBlocking = context.systemctl.is_enabled(EARLY_BOOT_UNIT)
    mod.enableExcludeWrapper = has_exclude
    mod.gui_enable = has_gui
    if has_gui:
        mod.claim("mullvad-vpn")
    return mod
