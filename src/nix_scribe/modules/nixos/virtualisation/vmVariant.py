from nix_scribe.lib.nix_module import NixModule, option


class VmVariant(NixModule, prefix="virtualisation.vmVariant"):
    cores: int = option("virtualisation.cores", nix_default=1)
    memorySize: int = option("virtualisation.memorySize", nix_default=1024)
    diskSize: int = option("virtualisation.diskSize")
    qemu_options: list[str] = option("virtualisation.qemu.options")
