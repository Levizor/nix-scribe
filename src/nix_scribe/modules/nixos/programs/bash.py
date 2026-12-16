from nix_scribe.lib.nix_module import NixModule, option


class Bash(NixModule, prefix="programs.bash", claims={"bash"}):
    """Bash Shell Configuration"""

    enable: bool = option(nix_default=True)
    interactiveShellInit: str = option(nix_default="")
    loginShellInit: str = option(nix_default="")
    logout: str = option(nix_default="printf '\\e]0;\\a'\n")
    promptInit: str = option()
    shellAliases: dict[str, str] = option()
