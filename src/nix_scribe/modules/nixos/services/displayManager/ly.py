from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class Ly(
    NixModule,
    prefix="services.displayManager.ly",
    claims={"ly"},
):
    """Ly TUI display manager configuration."""

    enable: bool = option(nix_default=False)
    settings: dict[str, Any] = option()
