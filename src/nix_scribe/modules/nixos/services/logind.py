from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class Logind(NixModule, prefix="services.logind"):
    """Systemd login manager configuration."""

    settings_Login: dict[str, Any] = option(
        "settings.Login",
        nix_default={"KillUserProcesses": False},
    )
