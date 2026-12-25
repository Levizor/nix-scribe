from nix_scribe.lib.nix_module import NixModule, option


class ZshAutosuggestions(NixModule, claims={"zsh-autosuggestions"}):
    enable: bool = option(nix_default=False)


class ZshSyntaxHighlighting(NixModule, claims={"zsh-syntax-highlighting"}):
    enable: bool = option(nix_default=False)


class ZshOhMyZsh(NixModule, claims={"oh-my-zsh"}):
    enable: bool = option(nix_default=False)
    theme: str = option(nix_default="")
    plugins: list[str] = option()


class Zsh(NixModule, prefix="programs.zsh", claims={"zsh"}):
    """Zsh shell configuration"""

    enable: bool = option(nix_default=False)
    shellAliases: dict[str, str] = option()
    histSize: int = option(nix_default=2000)
    histFile: str = option(nix_default="$HOME/.zsh_history")
    enableCompletion: bool = option(nix_default=True)
    enableBashCompletion: bool = option(nix_default=False)
    setOptions: list[str] = option(
        nix_default=["HIST_IGNORE_DUPS", "SHARE_HISTORY", "HIST_FCNTL_LOCK"]
    )
    vteIntegration: bool = option(nix_default=False)
    autosuggestions: ZshAutosuggestions = option()
    syntaxHighlighting: ZshSyntaxHighlighting = option()
    ohMyZsh: ZshOhMyZsh = option()
