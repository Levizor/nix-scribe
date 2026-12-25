from nix_scribe.lib.nix_module import NixModule, option


class Bash(NixModule, prefix="programs.bash", claims={"bash"}):
    """Bash Shell Configuration"""

    enable: bool = option(nix_default=True)
    completion_enable: bool = option("completion.enable", nix_default=True)
    vteIntegration: bool = option(nix_default=False)
    blesh_enable: bool = option("blesh.enable", claims={"blesh"}, nix_default=False)
    undistractMe_enable: bool = option(
        "undistractMe.enable", claims={"undistract-me"}, nix_default=False
    )
    interactiveShellInit: str = option(nix_default="")
    loginShellInit: str = option(nix_default="")
    logout: str = option(nix_default="printf '\\e]0;\\a'\n")
    promptInit: str = option()
    shellAliases: dict[str, str] = option()
