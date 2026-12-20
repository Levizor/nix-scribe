from nix_scribe.lib.nix_module import NixModule, option


class LuksDevice(NixModule):
    """Per-device LUKS configuration under boot.initrd.luks.devices.<name>."""

    device: str = option()
    header: str = option()
    keyFile: str = option()
    keyFileOffset: int = option()
    keyFileSize: int = option()
    keyFileTimeout: int = option()
    allowDiscards: bool = option(nix_default=False)
    bypassWorkqueues: bool = option(nix_default=False)
    tryEmptyPassphrase: bool = option(nix_default=False)
    crypttabExtraOpts: list[str] = option()


class Luks(NixModule):
    """LUKS configuration under boot.initrd.luks."""

    devices: dict[str, LuksDevice] = option()


class Initrd(NixModule, prefix="boot.initrd"):
    """Initial ramdisk kernel modules and LUKS configuration."""

    kernelModules: list[str] = option()
    availableKernelModules: list[str] = option()
    luks: Luks = option()
