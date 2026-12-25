"""Detect gamescope installation and Vulkan WSI layer from the filesystem.

Fedora and Arch ship `/usr/bin/gamescope` with no `/etc` config files or systemd
units; Ubuntu noble does not package gamescope in main/universe. `enableWsi` is
detected from Vulkan implicit layer manifests (`VkLayer_FROG_gamescope_wsi*.json`)
or shared libraries across Arch, Fedora, and Debian/Ubuntu multiarch paths.
`capSysNice` is left unset because `SystemContext` does not inspect
`security.capability` extended attributes; `args` and `env` have no system-level
`/etc` config file and only exist as a NixOS `makeWrapper`.
"""

import posixpath

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.programs.gamescope import Gamescope

gamescope = Scanner("programs.gamescope")

WSI_LAYER_DIRS = (
    "/usr/share/vulkan/implicit_layer.d",
    "/etc/vulkan/implicit_layer.d",
)
WSI_LAYER_PREFIX = "VkLayer_FROG_gamescope_wsi"
WSI_LIBRARY_PATHS = (
    "/usr/lib/libVkLayer_FROG_gamescope_wsi.so",
    "/usr/lib64/libVkLayer_FROG_gamescope_wsi.so",
    "/usr/lib32/libVkLayer_FROG_gamescope_wsi.so",
    "/usr/lib/x86_64-linux-gnu/libVkLayer_FROG_gamescope_wsi.so",
)


def _has_wsi_layer(context: SystemContext) -> bool:
    for layer_dir in WSI_LAYER_DIRS:
        for path in context.list_files(layer_dir, suffix=".json"):
            if posixpath.basename(path).startswith(WSI_LAYER_PREFIX):
                return True
    return any(context.is_file(path) for path in WSI_LIBRARY_PATHS)


@gamescope.scanner()
def scan(context: SystemContext) -> Gamescope | None:
    if not context.find_executable_path("gamescope"):
        return None

    mod = Gamescope(enable=True)
    # Only set when detected so option-level gamescope-wsi claim stays inactive otherwise.
    if _has_wsi_layer(context):
        mod.enableWsi = True
    return mod
