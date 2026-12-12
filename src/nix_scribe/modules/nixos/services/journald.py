from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class Journald(NixModule, prefix="services.journald"):
    """Systemd journal daemon configuration."""

    settings_Journal: dict[str, Any] = option("settings.Journal")
