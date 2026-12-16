from nix_scribe.lib.nix_module import NixModule, option


class Nano(NixModule, prefix="programs.nano", claims={"nano"}):
    """nano editor"""

    enable: bool = option(nix_default=True)
    nanorc: str = option(nix_default="")
