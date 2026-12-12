from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class Polkit(NixModule, prefix="security.polkit", claims={"polkit"}):
    """Polkit authorization framework configuration"""

    enable: bool = option()
    enablePkexecWrapper: bool = option()
    adminIdentities: list[str] = option()
    extraArgs: list[str] = option()
    extraConfig: str = option()
    settings: dict[str, Any] = option()
