from nix_scribe.lib.nix_module import NixModule, option


class InputRemapper(
    NixModule,
    prefix="services.input-remapper",
    claims={"input-remapper"},
):
    """Input Remapper NixOS configuration."""

    enable: bool = option(nix_default=False)
    serviceWantedBy: list[str] = option(nix_default=["graphical.target"])
