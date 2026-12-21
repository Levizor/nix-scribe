from nix_scribe.lib.nix_module import NixModule, option


class Cron(NixModule, prefix="services.cron", claims={"cron", "cronie"}):
    """Vixie cron daemon and system-wide crontab configuration."""

    enable: bool = option(nix_default=False)
    mailto: str = option()
    systemCronJobs: list[str] = option()
