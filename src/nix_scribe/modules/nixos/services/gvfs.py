from nix_scribe.lib.nix_module import NixModule, option


class Gvfs(
    NixModule,
    prefix="services.gvfs",
    claims={"gvfs"},
):
    """GVfs virtual filesystem service configuration."""

    enable: bool = option(nix_default=False)
