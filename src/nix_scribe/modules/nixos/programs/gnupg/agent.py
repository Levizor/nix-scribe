from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class GnupgAgent(
    NixModule,
    prefix="programs.gnupg.agent",
    claims={"gnupg"},
):
    """GnuPG agent configuration."""

    enable: bool = option(nix_default=False)
    enableBrowserSocket: bool = option(nix_default=False)
    enableExtraSocket: bool = option(nix_default=False)
    enableSSHSupport: bool = option(nix_default=False)
    pinentryPackage: Any = option(arguments={"pkgs"})
    settings: dict[str, Any] = option()
