from nix_scribe.lib.packages.manager import PackageManager, register_package_manager
from nix_scribe.lib.packages.managers.apt import AptManager
from nix_scribe.lib.packages.managers.dnf import DnfManager
from nix_scribe.lib.packages.managers.flatpak import FlatpakManager
from nix_scribe.lib.packages.managers.pacman import PacmanManager

# Keep Flatpak after native distro managers so context.package_manager stays primary.
BUILTIN_PACKAGE_MANAGERS: tuple[type[PackageManager], ...] = (
    AptManager,
    DnfManager,
    PacmanManager,
    FlatpakManager,
)

for _pm_cls in BUILTIN_PACKAGE_MANAGERS:
    register_package_manager(_pm_cls)

__all__ = [
    "AptManager",
    "BUILTIN_PACKAGE_MANAGERS",
    "DnfManager",
    "FlatpakManager",
    "PacmanManager",
]
