"""Scan GVfs virtual filesystem daemon presence across user units and daemon paths.

Checks the systemd user unit `gvfs-daemon.service` plus the D-Bus session activation
file and distro-specific `gvfsd` binary locations (`/usr/libexec/gvfsd` on Fedora,
`/usr/lib/gvfs/gvfsd` on Ubuntu and Arch). Yields when `gvfs-daemon.service` is masked.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.gvfs import Gvfs

gvfs = Scanner("services.gvfs", phase=ScannerPhase.NORMAL)

GVFS_USER_UNIT = "gvfs-daemon.service"
GVFS_MARKERS = (
    "/usr/libexec/gvfsd",
    "/usr/lib/gvfs/gvfsd",
    "/usr/share/dbus-1/services/org.gtk.vfs.Daemon.service",
)


@gvfs.scanner()
def scan(context: SystemContext) -> Gvfs | None:
    if context.user_systemctl.is_masked(GVFS_USER_UNIT):
        return None

    if not context.user_systemctl.exists(GVFS_USER_UNIT) and not any(
        context.is_file(path) for path in GVFS_MARKERS
    ):
        return None

    return Gvfs(enable=True)
