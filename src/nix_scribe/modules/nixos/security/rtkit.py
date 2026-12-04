from nix_scribe.lib.nix_module import NixModule, option


class Rtkit(NixModule, prefix="security.rtkit", claims={"rtkit"}):
    """RealtimeKit system service"""

    enable: bool = option()
    args: list[str] = option()
