"""Scan system Zsh configuration for safe, structured NixOS options.

Reads `/etc/zsh/{zshenv,zprofile,zshrc}` (Debian/Ubuntu/Arch) and
`/etc/{zshenv,zprofile,zshrc}` (Fedora/RHEL) to extract aliases, history
settings, `setopt` flags, completion and VTE integration, and sourced
plugin/framework toggles. Raw distro rc files are never copied verbatim
because they ship stock distro boilerplate that hardcodes PATH entries
and plugin paths that do not exist on NixOS.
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
    "/etc/zsh/zshrc.local",
    "/etc/zshenv",
    "/etc/zprofile",
    "/etc/zshrc",
    "/etc/zshrc.local",
]
AUTOSUGGESTIONS_PLUGIN_PATHS = [
    "/usr/share/zsh/plugins/zsh-autosuggestions/zsh-autosuggestions.zsh",
    "/usr/share/zsh-autosuggestions/zsh-autosuggestions.zsh",
]


@zsh.scanner()
def scan(context: SystemContext) -> Zsh | None:
    if not context.find_executable_path("zsh"):
        return None

    aliases: dict[str, str] = {}
    set_options: list[str] = []
    hist_size: int | None = None
    hist_file: str | None = None
    enable_bash_completion = False
    vte_integration = False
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

        for opt in parsed.set_options:
            if opt not in set_options:
                set_options.append(opt)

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
            elif basename == "vte.sh" or (
                basename.startswith("vte-") and basename.endswith(".sh")
            ):
                vte_integration = True

        if parsed.oh_my_zsh_theme:
            oh_my_zsh_theme = parsed.oh_my_zsh_theme
        for plugin in parsed.oh_my_zsh_plugins:
            if plugin not in oh_my_zsh_plugins:
                oh_my_zsh_plugins.append(plugin)

    mod = Zsh(enable=True)
    if aliases:
        mod.shellAliases = aliases
    if set_options:
        mod.setOptions = set_options
    if hist_size is not None:
        mod.histSize = hist_size
    if hist_file is not None:
        mod.histFile = hist_file
    if enable_bash_completion:
        mod.enableBashCompletion = True
    if vte_integration:
        mod.vteIntegration = True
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
