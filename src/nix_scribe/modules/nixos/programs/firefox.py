from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class Firefox(NixModule, prefix="programs.firefox", claims={"firefox"}):
    """Firefox web browser."""

    enable: bool = option(nix_default=False)
    policies: dict[str, Any] = option()
