from nix_scribe.lib.nix_module import NixModule, option


class VmVariant(NixModule, prefix="virtualisation.vmVariant"):
    cores: int = option("virtualisation.cores")
    memorySize: int = option("virtualisation.memorySize")
    diskSize: int = option("virtualisation.diskSize")
    qemu_options: list[str] = option("virtualisation.qemu.options")
