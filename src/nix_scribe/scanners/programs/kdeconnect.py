"""Scan for KDE Connect or GNOME GSConnect installations.

Detects kdeconnect-cli/kdeconnectd binaries (Arch, Ubuntu, Fedora) and the XDG
autostart entry /etc/xdg/autostart/org.kde.kdeconnect.daemon.desktop. Falls back
to system-wide GSConnect extension detection, setting package to
pkgs.gnomeExtensions.gsconnect. NixOS opens TCP/UDP 1714-1764 by default.
"""

from nix_scribe.export import nix_raw
from nix_scribe.lib.claims import PortClaim
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.diagnostics import Diagnostics
from nix_scribe.lib.firewall import apply_open_firewall
from nix_scribe.lib.scanner import Scanner
from nix_scribe.modules.nixos.programs.kdeconnect import Kdeconnect

kdeconnect = Scanner("programs.kdeconnect")

KDECONNECT_BINARIES = ("kdeconnect-cli", "kdeconnectd")
KDECONNECT_PATHS = ["/etc/xdg/autostart/org.kde.kdeconnect.daemon.desktop"]
GSCONNECT_EXTENSION_PATH = (
    "/usr/share/gnome-shell/extensions/gsconnect@andyholmes.github.io"
)
KDECONNECT_PORTS = (
    PortClaim("tcp", 1714, 1764),
    PortClaim("udp", 1714, 1764),
)


@kdeconnect.scanner()
def scan(
    context: SystemContext,
    diagnostics: Diagnostics | None = None,
) -> Kdeconnect | None:
    has_kdeconnect = any(
        context.find_executable_path(b) for b in KDECONNECT_BINARIES
    ) or any(context.path_exists(p) for p in KDECONNECT_PATHS)

    if has_kdeconnect:
        mod = Kdeconnect(enable=True)
    elif context.path_exists(GSCONNECT_EXTENSION_PATH):
        mod = Kdeconnect(
            enable=True,
            package=nix_raw("pkgs.gnomeExtensions.gsconnect"),
        )
    else:
        return None

    apply_open_firewall(mod, context, KDECONNECT_PORTS, diagnostics=diagnostics)
    return mod
