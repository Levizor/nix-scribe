from nix_scribe.modules.nixos.virtualisation.vmVariant import VmVariant
from nix_scribe.scanners.virtualisation.vmVariant import vmVariant


def test_virtualisation_scanner_disabled_by_default():
    assert vmVariant.default_enabled is False


def test_virtualisation_scanner():
    mod = vmVariant.scan()

    assert isinstance(mod, VmVariant)
    assert mod is not None
    assert mod.cores == 4
    assert mod.memorySize == 8128
    assert mod.diskSize == 10240
    assert "-display sdl,gl=on" in mod.qemu_options

    cfg = mod.to_config()
    assert (
        cfg.get(("virtualisation", "vmVariant", "virtualisation", "cores")).value == 4
    )
    assert (
        cfg.get(
            ("virtualisation", "vmVariant", "virtualisation", "qemu", "options")
        ).value
        == mod.qemu_options
    )
