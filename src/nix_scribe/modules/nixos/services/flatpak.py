from nix_scribe.lib.nix_module import NixModule, option


class Flatpak(
    NixModule,
    prefix="services.flatpak",
    claims={"flatpak"},
):
    """Flatpak application sandboxing service configuration."""

    enable: bool = option(nix_default=False)
