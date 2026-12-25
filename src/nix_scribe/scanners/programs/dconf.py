"""Detect dconf presence from the dconf binary or /etc/dconf/db.

Fedora and Arch ship `/usr/bin/dconf` alongside `/etc/dconf/db`, while
Ubuntu splits the CLI (`dconf-cli`) from the backend/service without
creating `/etc/dconf/db` by default.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.programs.dconf import Dconf

dconf = Scanner("programs.dconf")

DCONF_DB_DIR = "/etc/dconf/db"


@dconf.scanner()
def scan(context: SystemContext) -> Dconf | None:
    if not context.find_executable_path("dconf") and not context.is_dir(DCONF_DB_DIR):
        return None

    return Dconf(enable=True)
