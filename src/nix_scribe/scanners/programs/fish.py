"""Scan system Fish shell configuration for structured aliases and abbreviations.

Reads `/etc/fish/conf.d/*.fish` (alphabetically) followed by
`/etc/fish/config.fish` across Ubuntu, Fedora, and Arch. Raw distro fish
scripts, comments, functions, and conditionals are intentionally not copied
into `shellInit` or `interactiveShellInit`.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.fish import parse_fish_config
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.programs.fish import Fish

fish = Scanner("programs.fish")

# Fish sources conf.d snippets before /etc/fish/config.fish.
FISH_CONFIG_PATHS = ["/etc/fish/conf.d", "/etc/fish/config.fish"]


@fish.scanner()
def scan(context: SystemContext) -> Fish | None:
    if not context.find_executable_path("fish"):
        return None

    reader = ConfigReader(
        context,
        parse_fish_config,
        normalize=False,
        suffix=".fish",
    )
    parsed = reader.read_merge_configs_from_paths_list(FISH_CONFIG_PATHS)

    mod = Fish(enable=True)
    aliases = parsed.get("aliases")
    if aliases:
        mod.shellAliases = aliases
    abbrs = parsed.get("abbrs")
    if abbrs:
        mod.shellAbbrs = abbrs

    return mod
