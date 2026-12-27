from nix_scribe.lib.packages.managers.apt import AptManager
from nix_scribe.lib.packages.managers.dnf import DnfManager
from nix_scribe.lib.packages.managers.pacman import PacmanManager

# Keep Flatpak registered after native distro managers so context.package_manager stays primary.
from nix_scribe.lib.packages.managers.flatpak import FlatpakManager  # isort: skip

__all__ = ["AptManager", "DnfManager", "FlatpakManager", "PacmanManager"]
