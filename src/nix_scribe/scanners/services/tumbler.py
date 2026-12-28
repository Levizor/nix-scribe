"""Scan Tumbler thumbnailer daemon presence across user units and distro markers.

Checks the systemd user unit `tumblerd.service`, D-Bus session activation files,
`/etc/xdg/tumbler/tumbler.rc` (Fedora/Arch and Ubuntu `tumbler-common`), and
distro-specific `tumblerd` binary paths (`/usr/lib/tumbler-1/tumblerd` on Arch,
`/usr/lib64/tumbler-1/tumblerd` on Fedora, multiarch `/usr/lib/*-linux-gnu/tumbler-1/tumblerd`
on Debian/Ubuntu). NixOS exposes only `services.tumbler.enable`, so `tumbler.rc` is used
solely as a presence marker. Yields when `tumblerd.service` is masked.
"""

from nix_scribe.lib.registry import presence_scanner
from nix_scribe.modules.nixos.services.tumbler import Tumbler

tumbler = presence_scanner(
    "services.tumbler",
    Tumbler,
    user_units=("tumblerd.service",),
    files=(
        "/usr/lib/tumbler-1/tumblerd",
        "/usr/lib64/tumbler-1/tumblerd",
        "/usr/lib/x86_64-linux-gnu/tumbler-1/tumblerd",
        "/usr/lib/aarch64-linux-gnu/tumbler-1/tumblerd",
        "/usr/share/dbus-1/services/org.freedesktop.thumbnails.Thumbnailer1.service",
        "/usr/share/dbus-1/services/org.xfce.Tumbler.Thumbnailer1.service",
        "/etc/xdg/tumbler/tumbler.rc",
    ),
    mask_user_units=("tumblerd.service",),
)
