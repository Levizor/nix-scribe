from nix_scribe.lib.asset import Asset
from nix_scribe.lib.nix_module import NixModule, option


class Grub(NixModule, prefix="boot.loader.grub", claims={"grub2"}):
    """GRUB Bootloader Configuration"""

    enable: bool = option()
    device: str = option(nix_default="")
    efiSupport: bool = option(nix_default=False)
    zfsSupport: bool = option(nix_default=False)
    default: str = option(nix_default="0")
    timeoutStyle: str = option(nix_default="menu")
    useOSProber: bool = option(nix_default=False)
    enableCryptodisk: bool = option(nix_default=False)
    splashImage: Asset = option()
