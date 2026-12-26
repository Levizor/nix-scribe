"""Scan system-wide GNU nano configuration into `programs.nano`.

Reads `/etc/nanorc`, keeping only active directives and dropping stock comments
plus distro-specific `/usr/share/nano/` syntax includes that do not exist on NixOS.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.programs.nano import Nano

nano = Scanner("programs.nano")

DISTRO_INCLUDE_PREFIX = "/usr/share/nano/"


def _extract_active_nanorc(text: str) -> str | None:
    lines: list[str] = []
    for line in text.splitlines():
        sline = line.strip()
        if not sline or sline.startswith("#"):
            continue
        if sline.startswith("include ") and DISTRO_INCLUDE_PREFIX in sline:
            continue
        lines.append(sline)
    return "\n".join(lines) if lines else None


@nano.scanner()
def scan(context: SystemContext) -> Nano | None:
    if not context.find_executable_path("nano"):
        return None

    mod = Nano(enable=True)

    if context.path_exists("/etc/nanorc"):
        content = context.read_file("/etc/nanorc")
        if content is not None:
            active = _extract_active_nanorc(content)
            if active is not None:
                mod.nanorc = active

    return mod
