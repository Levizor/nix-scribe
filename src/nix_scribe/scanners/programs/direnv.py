"""Scanner for programs.direnv.

Ubuntu, Fedora, and Arch ship only /usr/bin/direnv with no default /etc config.
If a system-wide /etc/direnv/direnv.toml exists, it is parsed into
programs.direnv.settings. On NixOS, programs.direnv sets
DIRENV_CONFIG=/etc/direnv and enables nix-direnv by default.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.parsers.toml import parse_toml
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.programs.direnv import Direnv

DIRENV_CONFIG_PATH = "/etc/direnv/direnv.toml"

direnv = Scanner("programs.direnv")


@direnv.scanner()
def scan(context: SystemContext) -> Direnv | None:
    has_bin = context.find_executable_path("direnv") is not None
    has_config = context.is_file(DIRENV_CONFIG_PATH)

    if not has_bin and not has_config:
        return None

    mod = Direnv(enable=True)

    if has_config:
        # TOML is already strongly typed; keep normalize=False so string values stay strings.
        reader = ConfigReader(context, parse_toml, normalize=False)
        settings = reader.read_config(DIRENV_CONFIG_PATH)
        if settings:
            mod.settings = settings

    return mod
