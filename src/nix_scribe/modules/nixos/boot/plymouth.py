from nix_scribe.lib.nix_module import NixModule, option


class Plymouth(NixModule, prefix="boot.plymouth", claims={"plymouth"}):
    """Plymouth boot splash screen configuration."""

    enable: bool = option(nix_default=False)
    showDelay: int | float = option(nix_default=0)
    extraConfig: str = option(nix_default="")
