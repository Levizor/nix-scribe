from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class Polkit(NixModule, prefix="security.polkit", claims={"polkit"}):
    """Polkit authorization framework configuration"""

    enable: bool = option(nix_default=False)
    enablePkexecWrapper: bool = option(nix_default=False)
    adminIdentities: list[str] = option(nix_default=["unix-group:wheel"])
    extraArgs: list[str] = option(nix_default=["--no-debug", "--log-level=notice"])
    extraConfig: str = option(nix_default="")
    settings: dict[str, Any] = option(
        nix_default={"Polkitd": {"ExpirationSeconds": 300}}
    )
