from nix_scribe.lib.nix_module import NixModule, option


class Tmux(NixModule, prefix="programs.tmux", claims={"tmux"}):
    """Enable and configure tmux system-wide."""

    enable: bool = option(nix_default=False)
    extraConfig: str = option(nix_default="")
