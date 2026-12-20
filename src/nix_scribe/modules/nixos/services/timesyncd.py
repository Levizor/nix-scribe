from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class Timesyncd(NixModule, prefix="services.timesyncd"):
    """Systemd NTP client daemon (systemd-timesyncd) configuration."""

    enable: bool = option()
    servers: list[str] = option()
    fallbackServers: list[str] = option()
    settings_Time: dict[str, Any] = option("settings.Time")
