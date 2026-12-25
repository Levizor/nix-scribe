from nix_scribe.lib.nix_module import NixModule, option


class Fprintd(
    NixModule,
    prefix="services.fprintd",
    claims={"fprintd"},
):
    """fprintd fingerprint authentication daemon configuration."""

    enable: bool = option(nix_default=False)
