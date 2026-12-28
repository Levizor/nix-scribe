"""Detect dconf presence from the dconf binary or /etc/dconf/db.

Fedora and Arch ship `/usr/bin/dconf` alongside `/etc/dconf/db`, while
Ubuntu splits the CLI (`dconf-cli`) from the backend/service without
creating `/etc/dconf/db` by default.
"""

from nix_scribe.lib.registry import presence_scanner
from nix_scribe.modules.nixos.programs.dconf import Dconf

dconf = presence_scanner(
    "programs.dconf",
    Dconf,
    binaries=("dconf",),
    dirs=("/etc/dconf/db",),
)
