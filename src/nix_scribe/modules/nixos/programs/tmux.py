from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class Tmux(NixModule, prefix="programs.tmux", claims={"tmux"}):
    """Enable and configure tmux system-wide."""

    enable: bool = option(nix_default=False)
    aggressiveResize: bool = option(nix_default=False)
    baseIndex: int = option(nix_default=0)
    clock24: bool = option(nix_default=False)
    escapeTime: int = option(nix_default=500)
    extraConfig: str = option(nix_default="")
    historyLimit: int = option(nix_default=2000)
    keyMode: str = option(nix_default="emacs")
    newSession: bool = option(nix_default=False)
    plugins: Any = option(arguments={"pkgs"})
    shortcut: str = option(nix_default="b")
    terminal: str = option(nix_default="screen")
