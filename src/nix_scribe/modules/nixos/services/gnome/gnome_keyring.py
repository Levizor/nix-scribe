from nix_scribe.lib.nix_module import NixModule, option


class GnomeKeyring(
    NixModule,
    prefix="services.gnome.gnome-keyring",
    claims={"gnome-keyring"},
):
    """GNOME Keyring daemon service configuration."""

    enable: bool = option(nix_default=False)
