from nix_scribe.lib.nix_module import NixModule, option


class Ratbagd(
    NixModule,
    prefix="services.ratbagd",
    claims={"libratbag"},
):
    """ratbagd gaming mouse configuration daemon."""

    enable: bool = option(nix_default=False)
