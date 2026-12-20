from nix_scribe.lib.nix_module import NixModule, option


class Initrd(NixModule, prefix="boot.initrd"):
    """Initial ramdisk kernel modules configuration."""

    kernelModules: list[str] = option()
