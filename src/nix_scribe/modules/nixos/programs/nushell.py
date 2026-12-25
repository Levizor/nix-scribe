from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class Nushell(NixModule, prefix="programs.nushell", claims={"nushell"}):
    """Nushell configuration."""

    enable: bool = option(nix_default=False)
    plugins: Any = option(arguments={"pkgs"})
