"""Scan system Bash configuration for safe, portable NixOS options.

Reads `/etc/bash.bashrc` (Debian/Ubuntu/Arch) or `/etc/bashrc` (Fedora/RHEL)
only to extract explicit `alias` definitions. Raw distro `/etc/profile`,
`/etc/bashrc`, and `/etc/bash_logout` files are intentionally not copied
verbatim because they overwrite `PATH` (wiping `/run/current-system/sw/bin`)
and source distro-specific completion paths that break NixOS shells.
"""

import re

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.programs.bash import Bash

bash = Scanner("programs.bash")

BASHRC_PATHS = ["/etc/bash.bashrc", "/etc/bashrc"]

_ALIAS_RE = re.compile(r'^\s*alias(?:\s+--)?\s+([^=\s]+)=(?:([\'"])(.*?)\2|([^\s]+))')


def _parse_aliases(content: str) -> dict[str, str]:
    """Extract shell alias definitions from a bashrc file."""
    aliases: dict[str, str] = {}
    for line in content.splitlines():
        match = _ALIAS_RE.match(line.strip())
        if match:
            name, _, quoted_val, unquoted_val = match.groups()
            aliases[name] = quoted_val if quoted_val is not None else unquoted_val
    return aliases


@bash.scanner()
def scan(context: SystemContext) -> Bash | None:
    if context.find_executable_path("bash") is None:
        return None

    mod = Bash(enable=True)

    for path in BASHRC_PATHS:
        if context.path_exists(path):
            content = context.read_file(path)
            if content is None:
                continue
            aliases = _parse_aliases(content)
            if aliases:
                mod.shellAliases = aliases
            break

    return mod
