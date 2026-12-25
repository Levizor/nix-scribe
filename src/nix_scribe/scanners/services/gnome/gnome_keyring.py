"""Scan GNOME Keyring daemon presence across binary, user units, and XDG autostart.

Ubuntu, Fedora, and Arch ship `/usr/bin/gnome-keyring-daemon` and XDG autostart
entries under `/etc/xdg/autostart/gnome-keyring-*.desktop` (`ssh` is omitted on
Arch). Modern setups also activate via `gnome-keyring-daemon.{service,socket}`
user units. Yields when either user unit is masked. NixOS configures D-Bus,
portal, `login` PAM integration, and the `cap_ipc_lock` wrapper automatically.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.gnome.gnome_keyring import GnomeKeyring

gnome_keyring = Scanner("services.gnome.gnome-keyring", phase=ScannerPhase.NORMAL)

GNOME_KEYRING_BINARY = "gnome-keyring-daemon"
GNOME_KEYRING_USER_UNITS = (
    "gnome-keyring-daemon.service",
    "gnome-keyring-daemon.socket",
)
GNOME_KEYRING_AUTOSTART_FILES = (
    "/etc/xdg/autostart/gnome-keyring-secrets.desktop",
    "/etc/xdg/autostart/gnome-keyring-pkcs11.desktop",
    "/etc/xdg/autostart/gnome-keyring-ssh.desktop",
)


@gnome_keyring.scanner()
def scan(context: SystemContext) -> GnomeKeyring | None:
    if any(context.user_systemctl.is_masked(u) for u in GNOME_KEYRING_USER_UNITS):
        return None

    has_unit = any(context.user_systemctl.exists(u) for u in GNOME_KEYRING_USER_UNITS)
    has_binary = context.find_executable_path(GNOME_KEYRING_BINARY) is not None
    has_autostart = any(context.is_file(p) for p in GNOME_KEYRING_AUTOSTART_FILES)

    if not (has_unit or has_binary or has_autostart):
        return None

    return GnomeKeyring(enable=True)
