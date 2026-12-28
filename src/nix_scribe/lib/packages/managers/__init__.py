from nix_scribe.lib.packages.manager import PackageManager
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

__all__ = [
    "AptManager",
    "BUILTIN_PACKAGE_MANAGERS",
    "DnfManager",
    "FlatpakManager",
    "PacmanManager",
]
