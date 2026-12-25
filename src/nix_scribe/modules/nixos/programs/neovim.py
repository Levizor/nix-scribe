from nix_scribe.lib.nix_module import NixModule, option


class Neovim(NixModule, prefix="programs.neovim", claims={"neovim"}):
    """Enable neovim editor."""

    enable: bool = option(nix_default=False)
    defaultEditor: bool = option(nix_default=False)
    viAlias: bool = option(nix_default=False)
    vimAlias: bool = option(nix_default=False)
