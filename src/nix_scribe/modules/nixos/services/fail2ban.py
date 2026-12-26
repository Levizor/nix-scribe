from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class Fail2banBantimeIncrement(NixModule):
    enable: bool = option(nix_default=False)
    factor: str = option()
    formula: str = option()
    maxtime: str = option()
    multipliers: str = option()
    overalljails: bool = option()
    rndtime: str = option()


class Fail2ban(NixModule, prefix="services.fail2ban", claims={"fail2ban"}):
    """Fail2ban intrusion prevention service."""

    banaction: str = option()
    banaction_allports: str = option("banaction-allports")
    bantime: str = option(nix_default="10m")
    bantime_increment: Fail2banBantimeIncrement = option("bantime-increment")
    daemonSettings: dict[str, Any] = option()
    enable: bool = option(nix_default=False)
    ignoreIP: list[str] = option()
    jails: dict[str, Any] = option()
    maxretry: int = option(nix_default=3)
