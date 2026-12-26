"""Detect mtr network diagnostics tool installation from PATH.

Ubuntu, Fedora, and Arch ship `/usr/bin/mtr` and `/usr/bin/mtr-packet` with no
`/etc` config files or systemd units. Fedora packages the GTK frontend as
`mtr-gtk` providing `/usr/bin/xmtr`, which maps to `pkgs.mtr-gui`. On Ubuntu
(`mtr` vs `mtr-tiny`) and Arch (`mtr-gtk` vs `mtr`), both variants ship only
`/usr/bin/mtr` and differ by linked GTK3 libraries, which are not inspected.
"""

from nix_scribe.export.expr import nix_raw
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.programs.mtr import Mtr

mtr = Scanner("programs.mtr")

MTR_BINARY = "mtr"
MTR_GUI_BINARY = "xmtr"


@mtr.scanner()
def scan(context: SystemContext) -> Mtr | None:
    has_mtr = context.find_executable_path(MTR_BINARY) is not None
    has_xmtr = context.find_executable_path(MTR_GUI_BINARY) is not None
    if not has_mtr and not has_xmtr:
        return None

    mod = Mtr(enable=True)
    # Only set when the GTK frontend binary is present so the mtr-gui claim stays inactive otherwise.
    if has_xmtr:
        mod.package = nix_raw("pkgs.mtr-gui")
    return mod
