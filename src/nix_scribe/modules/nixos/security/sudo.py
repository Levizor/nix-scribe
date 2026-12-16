from nix_scribe.lib.nix_module import NixModule, option


class Sudo(NixModule, prefix="security.sudo", claims={"sudo"}):
    """Sudo Configuration"""

    enable: bool = option(nix_default=True)
    execWheelOnly: bool = option(nix_default=False)
    wheelNeedsPassword: bool = option(nix_default=True)
    keepTerminfo: bool = option(nix_default=True)
    extraConfig: str = option(nix_default="")
