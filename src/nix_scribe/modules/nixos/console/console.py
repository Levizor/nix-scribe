from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class Console(NixModule, prefix="console", claims={"kbd"}):
    """Virtual console keymap, font, and early setup configuration."""

    keyMap: str = option(nix_default="us")
    font: str = option()
    packages: Any = option(arguments={"pkgs"})
    earlySetup: bool = option(nix_default=False)
