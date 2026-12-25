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
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.programs.bash import Bash

bash = Scanner("programs.bash")

BASHRC_PATHS = ["/etc/bash.bashrc", "/etc/bashrc"]
BASHRC_DROPIN_DIRS = ["/etc/bashrc.d", "/etc/bash.bashrc.d"]

_ALIAS_RE = re.compile(r'^\s*alias(?:\s+--)?\s+([^=\s]+)=(?:([\'"])(.*?)\2|([^\s]+))')
_SOURCE_RE = re.compile(
    r'(?:^|[;&|]|\bthen|\belse)\s*(?:\.|source)\s+(?:([\'"])([^\'"]+)\1|([^\s;&|#]+))'
)
_DISABLE_COMPLETION_RE = re.compile(
    r"(?:^|[;&|]|\bthen|\belse)\s*shopt\s+-[a-zA-Z]*u[a-zA-Z]*\s+progcomp\b"
)
_ENABLE_COMPLETION_RE = re.compile(
    r"(?:^|[;&|]|\bthen|\belse)\s*shopt\s+-[a-zA-Z]*s[a-zA-Z]*\s+progcomp\b"
)
_VTE_RE = re.compile(r"(?:^|/)vte(?:-[\d.]+)?\.sh$")
_BLESH_RE = re.compile(r"(?:^|/)ble\.sh$")
_UNDISTRACT_ME_RE = re.compile(r"(?:^|/)(?:undistract-me\.sh|long-running\.bash)$")


def _strip_comment(line: str) -> str:
    """Remove unquoted shell comments from a single line."""
    quote: str | None = None
    escaped = False
    for idx, ch in enumerate(line):
        if escaped:
            escaped = False
            continue
        if ch == "\\" and quote != "'":
            escaped = True
            continue
        if quote is not None:
            if ch == quote:
                quote = None
            continue
        if ch in ("'", '"'):
            quote = ch
        elif ch == "#" and (
            idx == 0 or line[idx - 1].isspace() or line[idx - 1] in ";&|"
        ):
            return line[:idx].strip()
    return line.strip()


def _parse_aliases(content: str) -> dict[str, str]:
    """Extract active shell alias definitions from a bashrc file."""
    aliases: dict[str, str] = {}
    for raw_line in content.splitlines():
        line = _strip_comment(raw_line)
        if not line:
            continue
        match = _ALIAS_RE.match(line)
        if match:
            name, _, quoted_val, unquoted_val = match.groups()
            aliases[name] = quoted_val if quoted_val is not None else unquoted_val
    return aliases


def _collect_rc_files(context: SystemContext) -> list[str]:
    files: list[str] = []
    for path in BASHRC_PATHS:
        if context.path_exists(path):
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
        content = context.read_file(path)
        if not content:
            continue

        aliases.update(_parse_aliases(content))

        for raw_line in content.splitlines():
            line = _strip_comment(raw_line)
            if not line:
                continue

            if _DISABLE_COMPLETION_RE.search(line):
                completion_disabled = True
            elif _ENABLE_COMPLETION_RE.search(line):
                completion_disabled = False

            for match in _SOURCE_RE.finditer(line):
                sourced = match.group(2) or match.group(3)
                if _VTE_RE.search(sourced):
                    mod.vteIntegration = True
                elif _BLESH_RE.search(sourced):
                    mod.blesh_enable = True
                elif _UNDISTRACT_ME_RE.search(sourced):
                    mod.undistractMe_enable = True

    if aliases:
        mod.shellAliases = aliases
    if completion_disabled:
        # NixOS defaults programs.bash.completion.enable to true; only emit when disabled.
        mod.completion_enable = False

    return mod
