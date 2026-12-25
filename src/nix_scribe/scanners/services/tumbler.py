"""Scan Tumbler thumbnailer daemon presence across user units and distro markers.

Checks the systemd user unit `tumblerd.service`, D-Bus session activation files,
`/etc/xdg/tumbler/tumbler.rc` (Fedora/Arch and Ubuntu `tumbler-common`), and
distro-specific `tumblerd` binary paths (`/usr/lib/tumbler-1/tumblerd` on Arch,
`/usr/lib64/tumbler-1/tumblerd` on Fedora, multiarch `/usr/lib/*-linux-gnu/tumbler-1/tumblerd`
on Debian/Ubuntu). NixOS exposes only `services.tumbler.enable`, so `tumbler.rc` is used
solely as a presence marker. Yields when `tumblerd.service` is masked.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.tumbler import Tumbler

tumbler = Scanner("services.tumbler", phase=ScannerPhase.NORMAL)

TUMBLER_USER_UNIT = "tumblerd.service"
TUMBLER_MARKERS = (
    "/usr/lib/tumbler-1/tumblerd",
    "/usr/lib64/tumbler-1/tumblerd",
    "/usr/lib/x86_64-linux-gnu/tumbler-1/tumblerd",
    "/usr/lib/aarch64-linux-gnu/tumbler-1/tumblerd",
    "/usr/share/dbus-1/services/org.freedesktop.thumbnails.Thumbnailer1.service",
    "/usr/share/dbus-1/services/org.xfce.Tumbler.Thumbnailer1.service",
    "/etc/xdg/tumbler/tumbler.rc",
)


@tumbler.scanner()
def scan(context: SystemContext) -> Tumbler | None:
    if context.user_systemctl.is_masked(TUMBLER_USER_UNIT):
        return None

    if not context.user_systemctl.exists(TUMBLER_USER_UNIT) and not any(
        context.is_file(path) for path in TUMBLER_MARKERS
    ):
        return None

    return Tumbler(enable=True)
