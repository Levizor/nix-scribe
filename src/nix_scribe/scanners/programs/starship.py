"""Scanner for the Starship shell prompt (`programs.starship`).

Checks for the `starship` binary and an optional system-wide `/etc/starship.toml`
(Arch/Fedora/Ubuntu packages ship `/usr/bin/starship` with no `/etc` defaults).
Per-user `~/.config/starship.toml` files and shell init snippets are out of scope;
NixOS handles shell integration defaults when `programs.starship.enable` is true.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.parsers.toml import parse_toml
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.programs.starship import Starship

starship = Scanner("programs.starship")

CONFIG_PATH = "/etc/starship.toml"


@starship.scanner()
def scan(context: SystemContext) -> Starship | None:
    if not context.find_executable_path("starship"):
        return None

    mod = Starship(enable=True)

    # Preserve TOML key casing and nested tables for pkgs.formats.toml.
    if context.is_file(CONFIG_PATH):
        reader = ConfigReader(context, parse_toml, normalize=False)
        settings = reader.read_config(CONFIG_PATH)
        if settings:
            mod.settings = settings

    return mod
