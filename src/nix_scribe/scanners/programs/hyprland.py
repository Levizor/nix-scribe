from nix_scribe.lib.scanner import presence_scanner
from nix_scribe.modules.nixos.programs.hyprland import Hyprland

hyprland = presence_scanner("programs.hyprland", Hyprland, binaries=("Hyprland",))
