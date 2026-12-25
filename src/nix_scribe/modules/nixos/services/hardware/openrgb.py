from nix_scribe.lib.nix_module import NixModule, option


class Openrgb(
    NixModule,
    prefix="services.hardware.openrgb",
    claims={"openrgb"},
):
    """OpenRGB SDK server NixOS configuration."""

    enable: bool = option(nix_default=False)
    server_host: str = option("server.host", nix_default="127.0.0.1")
    server_port: int = option("server.port", nix_default=6742)
    startupProfile: str = option()
