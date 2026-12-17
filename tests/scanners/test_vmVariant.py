from nix_scribe.lib.context import SystemContext
from nix_scribe.modules.nixos.virtualisation.vmVariant import VmVariant
from nix_scribe.scanners.virtualisation.vmVariant import vmVariant


def test_virtualisation_scanner_disabled_by_default():
    assert vmVariant.default_enabled is False


def test_virtualisation_scanner(tmp_path):
    context = SystemContext(tmp_path)
    mod = vmVariant.scan(context)

    assert isinstance(mod, VmVariant)
    assert mod is not None
    assert mod.virtualisation["cores"] == 4
    assert mod.virtualisation["memorySize"] == 8128
    assert mod.virtualisation["diskSize"] == 10240
