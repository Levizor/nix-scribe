from nix_scribe.lib.context import SystemContext
from nix_scribe.modules.nixos.virtualisation.virtualisation import Virtualisation
from nix_scribe.scanners.virtualisation.virtualisation import virtualisation


def test_virtualisation_scanner_disabled_by_default():
    assert virtualisation.default_enabled is False


def test_virtualisation_scanner(tmp_path):
    context = SystemContext(tmp_path)
    mod = virtualisation.scan(context)

    assert isinstance(mod, Virtualisation)
    assert mod.virtualisation is not None
    assert mod.virtualisation.cores == 4
    assert mod.virtualisation.memorySize == 8128
    assert mod.virtualisation.diskSize == 10240

    cfg = mod.to_config()
    assert (
        cfg.get(("virtualisation", "vmVariant", "virtualisation", "cores")).value == 4
    )
    assert (
        cfg.get(("virtualisation", "vmVariant", "virtualisation", "memorySize")).value
        == 8128
    )
    assert (
        cfg.get(("virtualisation", "vmVariant", "virtualisation", "diskSize")).value
        == 10240
    )
    assert (
        "-cpu host"
        in cfg.get(
            ("virtualisation", "vmVariant", "virtualisation", "qemu", "options")
        ).value
    )
