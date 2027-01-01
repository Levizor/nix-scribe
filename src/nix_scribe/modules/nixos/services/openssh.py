from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class OpenSSH(NixModule, prefix="services.openssh", claims={"openssh"}):
    """OpenSSH Secure Shell Service"""

    enable: bool = option(nix_default=False)
    openFirewall: bool = option(nix_default=True)
    ports: list[int] = option(nix_default=[22])
    hostKeys: list[dict[str, Any]] = option()
    settings: dict[str, Any] = option(
        nix_default={
            "AuthorizedPrincipalsFile": "none",
            "GatewayPorts": "no",
            "KbdInteractiveAuthentication": True,
            "LogLevel": "INFO",
            "PasswordAuthentication": True,
            "PermitRootLogin": "prohibit-password",
            "PrintMotd": False,
            "StrictModes": True,
            "UseDns": False,
            "UsePAM": True,
            "X11Forwarding": False,
        }
    )
