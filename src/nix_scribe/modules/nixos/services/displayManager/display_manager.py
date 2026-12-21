from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class DisplayManager(NixModule, prefix="services.displayManager"):
    """Shared display manager configuration"""

    # Intentionally omits nix_default so `--defaults strip` preserves explicit `null` overrides.
    defaultSession: Any = option()
