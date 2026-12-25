"""Scan for Thunar and installed Thunar plugins.

Checks for the `thunar` executable on PATH, maps external thunarx-3 plugins
under /usr/lib/thunarx-3 (Arch), /usr/lib64/thunarx-3 (Fedora), and multiarch
/usr/lib/<arch>-linux-gnu/thunarx-3 (Debian/Ubuntu), and detects the
standalone `thunar-volman` binary. Built-in plugins shipped by Thunar itself
(apr, sbr, uca, wallpaper) are intentionally ignored.
"""

from nix_scribe.export.expr import nix_raw, nix_with_expr
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.programs.thunar import Thunar

thunar = Scanner("programs.thunar")

THUNARX_PLUGIN_DIRS = (
    "/usr/lib/thunarx-3",
    "/usr/lib64/thunarx-3",
    "/usr/lib/x86_64-linux-gnu/thunarx-3",
    "/usr/lib/aarch64-linux-gnu/thunarx-3",
)

THUNARX_PLUGINS: dict[str, str] = {
    "thunar-archive-plugin.so": "thunar-archive-plugin",
    "thunar-dropbox.so": "thunar-dropbox-plugin",
    "thunar-media-tags-plugin.so": "thunar-media-tags-plugin",
    "thunar-shares-plugin.so": "thunar-shares-plugin",
    "thunar-vcs-plugin.so": "thunar-vcs-plugin",
}


@thunar.scanner()
def scan(context: SystemContext) -> Thunar | None:
    if not context.find_executable_path("thunar"):
        return None

    plugins: set[str] = set()
    for plugin_dir in THUNARX_PLUGIN_DIRS:
        if not context.is_dir(plugin_dir):
            continue
        for entry in context.list_directory(plugin_dir):
            attr = THUNARX_PLUGINS.get(entry)
            if attr:
                plugins.add(attr)

    # thunar-volman ships a binary rather than a thunarx-3 shared library.
    if context.find_executable_path("thunar-volman"):
        plugins.add("thunar-volman")

    mod = Thunar(enable=True)
    if plugins:
        sorted_plugins = sorted(plugins)
        mod.plugins = nix_with_expr("pkgs", [nix_raw(attr) for attr in sorted_plugins])
        mod.claim(*sorted_plugins)
    return mod
