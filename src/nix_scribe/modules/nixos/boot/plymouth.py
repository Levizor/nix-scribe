from nix_scribe.lib.nix_module import NixModule, option


class Plymouth(NixModule, prefix="boot.plymouth", claims={"plymouth"}):
    """Plymouth boot splash screen configuration."""

    enable: bool = option()
    showDelay: int | float = option()
    extraConfig: str = option()
