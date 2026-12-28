from nix_scribe.lib.registry import presence_scanner
from nix_scribe.modules.nixos.services.displayManager.cosmic_greeter import (
    CosmicGreeter,
)

cosmic_greeter = presence_scanner(
    "services.displayManager.cosmic-greeter",
    CosmicGreeter,
    units=("cosmic-greeter-daemon",),
)
