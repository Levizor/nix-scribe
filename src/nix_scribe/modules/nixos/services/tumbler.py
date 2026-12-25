from nix_scribe.lib.nix_module import NixModule, option


class Tumbler(
    NixModule,
    prefix="services.tumbler",
    claims={"tumbler"},
):
    """Tumbler D-Bus thumbnailer service configuration."""

    enable: bool = option(nix_default=False)
