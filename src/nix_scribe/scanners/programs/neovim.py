"""Scans Neovim installation, default editor settings, and vi/vim symlinks.

Checks for an `nvim` executable in standard binary paths, inspects Debian/Ubuntu
alternatives (`/usr/bin/editor`) plus `/etc/profile` and `/etc/environment` for
`EDITOR`/`VISUAL` pointing at `nvim`, and sets `viAlias`/`vimAlias` when
`/usr/bin/vi` or `/usr/bin/vim` symlinks to `nvim`.
"""

import posixpath
import re

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.programs.neovim import Neovim

neovim = Scanner("programs.neovim")

DEFAULT_EDITOR_PATHS = ["/etc/profile", "/etc/environment"]
EDITOR_ALTERNATIVE_PATH = "/usr/bin/editor"
VI_PATH = "/usr/bin/vi"
VIM_PATH = "/usr/bin/vim"

_NVIM_EDITOR_RE = re.compile(
    r"^\s*(?:export\s+)?(?:EDITOR|VISUAL)=['\"]?(?:[^'\"\s]*/)?nvim['\"]?\s*$",
    re.MULTILINE,
)


def _symlinks_to_nvim(context: SystemContext, path: str) -> bool:
    if not context.is_symlink(path):
        return False
    target = context.readlink(path, recursive=True)
    return target is not None and posixpath.basename(target) == "nvim"


def _is_default_editor(context: SystemContext) -> bool:
    if _symlinks_to_nvim(context, EDITOR_ALTERNATIVE_PATH):
        return True

    for file_path in DEFAULT_EDITOR_PATHS:
        if not context.is_file(file_path):
            continue
        content = context.read_file(file_path)
        if content is not None and _NVIM_EDITOR_RE.search(content):
            return True

    return False


@neovim.scanner()
def scan(context: SystemContext) -> Neovim | None:
    if not context.find_executable_path("nvim"):
        return None

    mod = Neovim(enable=True)
    if _is_default_editor(context):
        mod.defaultEditor = True
    if _symlinks_to_nvim(context, VI_PATH):
        mod.viAlias = True
    if _symlinks_to_nvim(context, VIM_PATH):
        mod.vimAlias = True

    return mod
