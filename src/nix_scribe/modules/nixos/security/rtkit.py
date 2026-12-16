from nix_scribe.lib.nix_module import NixModule, option


class Rtkit(NixModule, prefix="security.rtkit", claims={"rtkit"}):
    """RealtimeKit system service"""

    enable: bool = option(nix_default=False)
    args: list[str] = option()
