from nix_scribe.lib.nix_module import NixModule, option


class CloudflareWarp(
    NixModule,
    prefix="services.cloudflare-warp",
    claims={"cloudflare-warp"},
):
    """Cloudflare Zero Trust client daemon."""

    enable: bool = option(nix_default=False)
    openFirewall: bool = option(nix_default=True)
    rootDir: str = option(nix_default="/var/lib/cloudflare-warp")
    udpPort: int = option(nix_default=2408)
