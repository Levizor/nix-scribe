from nix_scribe.lib.nix_module import NixModule, option


class Vim(NixModule, prefix="programs.vim", claims={"vim"}):
    """Enable vim editor"""

    enable: bool = option(nix_default=False)
    defaultEditor: bool = option(nix_default=False)
