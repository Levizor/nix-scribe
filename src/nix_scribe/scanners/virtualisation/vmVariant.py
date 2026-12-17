from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.virtualisation.vmVariant import VmVariant

# Disabled by default so users do not get an unsolicited hardcoded vmVariant
# block unless they explicitly opt in via `-e virtualisation`.
vmVariant = Scanner("virtualisation.vmVariant", default_enabled=False)


@vmVariant.scanner()
def scan(context: SystemContext) -> VmVariant:
    return VmVariant(
        virtualisation={
            "cores": 4,
            "memorySize": 8128,
            "diskSize": 10240,
            "qemu_options": [
                "-machine q35,accel=kvm,smm=off,vmport=off",
                "-cpu host",
                "-global kvm-pit.lost_tick_policy=discard",
                "-vga none",
                "-device virtio-vga-gl",
                "-display sdl,gl=on",
            ],
        }
    )
