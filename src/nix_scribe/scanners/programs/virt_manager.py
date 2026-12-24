"""Detect virt-manager GUI installation from PATH."""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.programs.virt_manager import VirtManager

virt_manager = Scanner("programs.virt_manager")


@virt_manager.scanner()
def scan(context: SystemContext) -> VirtManager | None:
    if not context.find_executable_path("virt-manager"):
        return None

    return VirtManager(enable=True)
