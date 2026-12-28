"""Detect virt-manager GUI installation from PATH."""

from nix_scribe.lib.scanner import presence_scanner
from nix_scribe.modules.nixos.programs.virt_manager import VirtManager

virt_manager = presence_scanner(
    "programs.virt-manager",
    VirtManager,
    binaries=("virt-manager",),
)
