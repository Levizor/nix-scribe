from nix_scribe.lib.nix_module import NixModule, option


class Localsend(
    NixModule,
    prefix="programs.localsend",
    claims={"localsend"},
):
    """LocalSend local network file sharing."""

    enable: bool = option(nix_default=False)
    openFirewall: bool = option(nix_default=True)
