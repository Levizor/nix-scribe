from nix_scribe.lib.nix_module import NixModule, option


class Dconf(
    NixModule,
    prefix="programs.dconf",
    claims={"dconf"},
):
    """dconf configuration database service."""

    enable: bool = option(nix_default=False)
