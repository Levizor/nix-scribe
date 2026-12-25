from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class Direnv(NixModule, prefix="programs.direnv", claims={"direnv"}):
    """direnv environment switcher and shell integration."""

    enable: bool = option(nix_default=False)
    settings: dict[str, Any] = option()
