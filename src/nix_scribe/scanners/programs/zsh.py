"""Scan system Zsh configuration for safe, structured NixOS options.

Reads `/etc/zsh/{zshenv,zprofile,zshrc}` (Debian/Ubuntu/Arch) and
`/etc/{zshenv,zprofile,zshrc}` (Fedora/RHEL) to extract aliases, history
settings, completion compatibility, and sourced plugin/framework toggles.
Raw distro rc files are never copied verbatim because they often hardcode
distro PATH entries and plugin paths that do not exist on NixOS.
"""

import posixpath

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.zsh import parse_zsh_rc
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.programs.zsh import (
    Zsh,
    ZshAutosuggestions,
    ZshOhMyZsh,
    ZshSyntaxHighlighting,
)

zsh = Scanner("programs.zsh")

ZSH_RC_PATHS = [
    "/etc/zsh/zshenv",
    "/etc/zsh/zprofile",
    "/etc/zsh/zshrc",
    "/etc/zshenv",
    "/etc/zprofile",
    "/etc/zshrc",
]
AUTOSUGGESTIONS_PLUGIN_PATHS = [
    "/usr/share/zsh/plugins/zsh-autosuggestions/zsh-autosuggestions.zsh",
    "/usr/share/zsh-autosuggestions/zsh-autosuggestions.zsh",
]
_EQUIVALENT_DEFAULT_HIST_FILES = {
    "$HOME/.zsh_history",
    "${HOME}/.zsh_history",
    "~/.zsh_history",
}


@zsh.scanner()
def scan(context: SystemContext) -> Zsh | None:
    if not context.find_executable_path("zsh"):
        return None

    aliases: dict[str, str] = {}
    hist_size: int | None = None
    hist_file: str | None = None
    enable_bash_completion = False
    autosuggestions_enabled = any(
        context.path_exists(p) for p in AUTOSUGGESTIONS_PLUGIN_PATHS
    )
    syntax_highlighting_enabled = False
    oh_my_zsh_sourced = False
    oh_my_zsh_theme: str | None = None
    oh_my_zsh_plugins: list[str] = []

    for path in ZSH_RC_PATHS:
        if not context.is_file(path):
            continue
        content = context.read_file(path)
        if content is None:
            continue
        parsed = parse_zsh_rc(content)
        aliases.update(parsed.aliases)

        if parsed.hist_size is not None:
            hist_size = parsed.hist_size
        elif parsed.save_hist is not None and hist_size is None:
            hist_size = parsed.save_hist

        if parsed.hist_file is not None:
            hist_file = parsed.hist_file

        if parsed.enable_bashcompinit:
            enable_bash_completion = True

        for sourced in parsed.sourced_paths:
            basename = posixpath.basename(sourced)
            if basename == "zsh-autosuggestions.zsh":
                autosuggestions_enabled = True
            elif basename == "zsh-syntax-highlighting.zsh":
                syntax_highlighting_enabled = True
            elif basename == "oh-my-zsh.sh":
                oh_my_zsh_sourced = True

        if parsed.oh_my_zsh_theme:
            oh_my_zsh_theme = parsed.oh_my_zsh_theme
        for plugin in parsed.oh_my_zsh_plugins:
            if plugin not in oh_my_zsh_plugins:
                oh_my_zsh_plugins.append(plugin)

    mod = Zsh(enable=True)
    if aliases:
        mod.shellAliases = aliases
    if hist_size is not None and hist_size != 2000:
        mod.histSize = hist_size
    if hist_file is not None and hist_file not in _EQUIVALENT_DEFAULT_HIST_FILES:
        mod.histFile = hist_file
    if enable_bash_completion:
        mod.enableBashCompletion = True
    if autosuggestions_enabled:
        mod.autosuggestions = ZshAutosuggestions(enable=True)
    if syntax_highlighting_enabled:
        mod.syntaxHighlighting = ZshSyntaxHighlighting(enable=True)
    if oh_my_zsh_sourced:
        # Only enable oh-my-zsh when actually sourced, not merely installed.
        omz = ZshOhMyZsh(enable=True)
        if oh_my_zsh_theme:
            omz.theme = oh_my_zsh_theme
        if oh_my_zsh_plugins:
            omz.plugins = oh_my_zsh_plugins
        mod.ohMyZsh = omz

    return mod
