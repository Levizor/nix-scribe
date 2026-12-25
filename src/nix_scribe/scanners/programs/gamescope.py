"""Detect gamescope installation from PATH.

Fedora and Arch ship `/usr/bin/gamescope` with no `/etc` config files or systemd
units; Ubuntu noble does not package gamescope in main/universe. `capSysNice` is
left at its NixOS default (`false`) because `SystemContext` does not inspect
`security.capability` extended attributes.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.programs.gamescope import Gamescope

gamescope = Scanner("programs.gamescope")


@gamescope.scanner()
def scan(context: SystemContext) -> Gamescope | None:
    if not context.find_executable_path("gamescope"):
        return None

    return Gamescope(enable=True)
