"""Scan for Feral GameMode installations and system-wide /etc/gamemode.ini.

Detects gamemoded/gamemoderun binaries (Arch, Fedora, Ubuntu gamemode-daemon)
or /etc/security/limits.d/10-gamemode.conf, and parses optional /etc/gamemode.ini
into programs.gamemode.settings. Leaves enableRenice at its NixOS default (true).
"""

from functools import partial

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.ini import parse_ini
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.programs.gamemode import Gamemode

gamemode = Scanner("programs.gamemode")

GAMEMODE_BINARIES = ("gamemoded", "gamemoderun")
GAMEMODE_LIMITS_PATH = "/etc/security/limits.d/10-gamemode.conf"
GAMEMODE_CONFIG_PATH = "/etc/gamemode.ini"


@gamemode.scanner()
def scan(context: SystemContext) -> Gamemode | None:
    has_binary = any(context.find_executable_path(b) for b in GAMEMODE_BINARIES)
    has_limits = context.path_exists(GAMEMODE_LIMITS_PATH)
    has_config = context.path_exists(GAMEMODE_CONFIG_PATH)

    if not has_binary and not has_limits and not has_config:
        return None

    mod = Gamemode(enable=True)
    if has_config:
        # gamemode.ini uses '=' exclusively; restrict delimiters so colons in
        # custom hook commands are not split as key-value separators.
        reader = ConfigReader(
            context, partial(parse_ini, delimiters=("=",)), normalize=True
        )
        parsed = reader.read_config(GAMEMODE_CONFIG_PATH)
        settings = {section: values for section, values in parsed.items() if values}
        if settings:
            mod.settings = settings

    return mod
