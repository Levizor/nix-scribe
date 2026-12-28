"""Scan system Bash configuration for safe, portable NixOS options.

Reads `/etc/bash.bashrc` (Debian/Ubuntu/Arch) or `/etc/bashrc` (Fedora/RHEL)
plus drop-ins under `/etc/bashrc.d/` and `/etc/bash.bashrc.d/` to extract
explicit `alias` definitions and opt-in shell integrations (`vte`, `ble.sh`,
`undistract-me`) plus explicit `shopt -u progcomp`. Raw distro rc files are
not copied verbatim because they overwrite `PATH` and source distro paths
that break NixOS shells.
"""

import re

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.bash import parse_bashrc
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.programs.bash import Bash

bash = Scanner("programs.bash")

BASHRC_PATHS = ["/etc/bash.bashrc", "/etc/bashrc"]
BASHRC_DROPIN_DIRS = ["/etc/bashrc.d", "/etc/bash.bashrc.d"]

_VTE_RE = re.compile(r"(?:^|/)vte(?:-[\d.]+)?\.sh$")
_BLESH_RE = re.compile(r"(?:^|/)ble\.sh$")
_UNDISTRACT_ME_RE = re.compile(r"(?:^|/)(?:undistract-me\.sh|long-running\.bash)$")


def _collect_rc_files(context: SystemContext) -> list[str]:
    files: list[str] = []
    for path in BASHRC_PATHS:
        if context.is_file(path):
            files.append(path)
            break
    for directory in BASHRC_DROPIN_DIRS:
        files.extend(context.list_files(directory, suffix=".sh"))
    return files


@bash.scanner()
def scan(context: SystemContext) -> Bash | None:
    if context.find_executable_path("bash") is None:
        return None

    mod = Bash(enable=True)
    aliases: dict[str, str] = {}
    completion_disabled = False

    for path in _collect_rc_files(context):
        content = context.read_optional_file(path)
        if not content:
            continue

        parsed = parse_bashrc(content)
        aliases.update(parsed.aliases)
        if parsed.completion_disabled is not None:
            completion_disabled = parsed.completion_disabled

        for sourced in parsed.sourced:
            if _VTE_RE.search(sourced):
                mod.vteIntegration = True
            elif _BLESH_RE.search(sourced):
                mod.blesh_enable = True
            elif _UNDISTRACT_ME_RE.search(sourced):
                mod.undistractMe_enable = True

    if aliases:
        mod.shellAliases = aliases
    mod.completion_enable = not completion_disabled
    if mod.completion_enable:
        mod.claim("bash-completion")

    return mod
