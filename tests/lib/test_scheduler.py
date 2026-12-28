from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.nixscribe import NixScribe


def test_scanner_phase_values_and_ordering():
    assert ScannerPhase.NORMAL == 50
    assert ScannerPhase.LATE == 100
    assert ScannerPhase.NORMAL < ScannerPhase.LATE


def test_scanner_default_and_custom_phase():
    mod_default = Scanner("test.default")
    assert mod_default.phase == ScannerPhase.NORMAL

    mod_late = Scanner("test.late", phase=ScannerPhase.LATE)
    assert mod_late.phase == ScannerPhase.LATE


def test_nixscribe_schedules_modules_on_init():
    late_mod = Scanner("environment.systemPackages", phase=ScannerPhase.LATE)
    normal_mod_b = Scanner("services.openssh", phase=ScannerPhase.NORMAL)
    normal_mod_a = Scanner("programs.git", phase=ScannerPhase.NORMAL)

    modules = {
        "environment.systemPackages": late_mod,
        "services.openssh": normal_mod_b,
        "programs.git": normal_mod_a,
    }

    scribe = NixScribe(scanners=modules)

    expected_order = [
        "programs.git",
        "services.openssh",
        "environment.systemPackages",
    ]
    assert list(scribe.scanners.keys()) == expected_order
    assert list(scribe.results.keys()) == expected_order


def test_nixscribe_schedules_empty():
    scribe = NixScribe(scanners={})
    assert scribe.scanners == {}
    assert scribe.results == {}
