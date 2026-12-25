from nix_scribe.lib.nix_module import NixModule, option


class VirtManager(
    NixModule,
    prefix="programs.virt-manager",
    claims={"virt-manager"},
):
    """Virt-Manager GUI configuration."""

    enable: bool = option(nix_default=False)
