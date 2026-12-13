from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class Resolved(NixModule, prefix="services.resolved"):
    """Systemd DNS resolver daemon (systemd-resolved) configuration."""

    enable: bool = option()
    settings_Resolve: dict[str, Any] = option("settings.Resolve")
    dnsDelegates: dict[str, Any] = option()
