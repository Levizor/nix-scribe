from nix_scribe.lib.nix_module import NixModule, option


class Xonsh(NixModule, prefix="programs.xonsh", claims={"xonsh"}):
    """xonsh shell configuration"""

    enable: bool = option(nix_default=False)
    config: str = option(nix_default="")
