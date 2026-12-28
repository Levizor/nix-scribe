"""Scan GVfs virtual filesystem daemon presence across user units and daemon paths.

Checks the systemd user unit `gvfs-daemon.service` plus the D-Bus session activation
file and distro-specific `gvfsd` binary locations (`/usr/libexec/gvfsd` on Fedora,
`/usr/lib/gvfs/gvfsd` on Ubuntu and Arch). Yields when `gvfs-daemon.service` is masked.
"""

from nix_scribe.lib.registry import presence_scanner
from nix_scribe.modules.nixos.services.gvfs import Gvfs

gvfs = presence_scanner(
    "services.gvfs",
    Gvfs,
    user_units=("gvfs-daemon.service",),
    files=(
        "/usr/libexec/gvfsd",
        "/usr/lib/gvfs/gvfsd",
        "/usr/share/dbus-1/services/org.gtk.vfs.Daemon.service",
    ),
    mask_user_units=("gvfs-daemon.service",),
)
