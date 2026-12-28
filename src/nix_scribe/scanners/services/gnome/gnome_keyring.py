"""Scan GNOME Keyring daemon presence across binary, user units, and XDG autostart.

Ubuntu, Fedora, and Arch ship `/usr/bin/gnome-keyring-daemon` and XDG autostart
entries under `/etc/xdg/autostart/gnome-keyring-*.desktop` (`ssh` is omitted on
Arch). Modern setups also activate via `gnome-keyring-daemon.{service,socket}`
user units. Yields when either user unit is masked. NixOS configures D-Bus,
portal, `login` PAM integration, and the `cap_ipc_lock` wrapper automatically.
"""

from nix_scribe.lib.registry import presence_scanner
from nix_scribe.modules.nixos.services.gnome.gnome_keyring import GnomeKeyring

gnome_keyring = presence_scanner(
    "services.gnome.gnome-keyring",
    GnomeKeyring,
    binaries=("gnome-keyring-daemon",),
    user_units=("gnome-keyring-daemon.service", "gnome-keyring-daemon.socket"),
    files=(
        "/etc/xdg/autostart/gnome-keyring-secrets.desktop",
        "/etc/xdg/autostart/gnome-keyring-pkcs11.desktop",
        "/etc/xdg/autostart/gnome-keyring-ssh.desktop",
    ),
    mask_user_units=("gnome-keyring-daemon.service", "gnome-keyring-daemon.socket"),
)
