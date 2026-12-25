"""Scan for tmux installation and system-wide /etc/tmux.conf configuration.

Ubuntu, Fedora, and Arch ship /usr/bin/tmux with no default /etc/tmux.conf;
Fedora additionally installs a template tmux@.service and adds tmux to
/etc/shells. Only non-empty, non-comment /etc/tmux.conf content is emitted as
programs.tmux.extraConfig.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.programs.tmux import Tmux

TMUX_CONF_PATH = "/etc/tmux.conf"

tmux = Scanner("programs.tmux")


def _has_active_config(text: str) -> bool:
    for line in text.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            return True
    return False


@tmux.scanner()
def scan(context: SystemContext) -> Tmux | None:
    if not context.find_executable_path("tmux"):
        return None

    mod = Tmux(enable=True)

    if context.is_file(TMUX_CONF_PATH):
        content = context.read_file(TMUX_CONF_PATH)
        if content is not None and _has_active_config(content):
            mod.extraConfig = content

    return mod
