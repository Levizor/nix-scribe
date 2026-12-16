from nix_scribe.lib.nix_module import NixModule, option


class SystemdBoot(NixModule, prefix="boot.loader.systemd-boot"):
    """systemd-boot UEFI Bootloader Configuration"""

    enable: bool = option(nix_default=False)
    consoleMode: str = option(nix_default="keep")
    editor: bool = option(nix_default=True)
    sortKey: str = option(nix_default="nixos")
    xbootldrMountPoint: str = option()
