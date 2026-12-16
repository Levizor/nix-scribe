from nix_scribe.lib.nix_module import NixModule, option


# Claim both river-classic (installed by the NixOS module) and river (resolved
# by pkgmap on Arch/Fedora) to avoid /bin/river collisions in systemPackages.
class RiverClassic(
    NixModule,
    prefix="programs.river-classic",
    claims={"river-classic", "river"},
):
    """River dynamic tiling Wayland compositor"""

    enable: bool = option(nix_default=False)
