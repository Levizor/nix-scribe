import pytest

from nix_scribe.lib.claims import ClaimRegistry
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import InvalidModuleError, Scanner, ScannerFilter
from nix_scribe.lib.state import ScanState


def test_parse_patterns():
    assert ScannerFilter._parse(["boot.*", "security.pam,networking"]) == [
        "boot.*",
        "security.pam",
        "networking",
    ]
    assert ScannerFilter._parse(None) == []


def test_scanner_filter_object():
    spec = ScannerFilter.from_raw(
        enable=["boot.kernel"], disable=["networking.*"], only=["boot.*"]
    )
    assert spec.enable == ("boot.kernel",)
    assert spec.disable == ("networking.*",)
    assert spec.only == ("boot.*",)

    assert spec.is_active("boot.kernel", is_default_blacklisted=True) is True
    assert spec.is_active("networking", is_default_blacklisted=False) is False
    assert spec.is_active("programs.bash", is_default_blacklisted=False) is False


def test_matches():
    spec = ScannerFilter()
    assert spec.matches("boot.loader.grub", ["boot.*"]) is True
    assert spec.matches("boot.loader.grub", ["boot.loader.grub"]) is True
    assert spec.matches("security.pam", ["boot.*"]) is False


def test_filter_modules_default_and_disable():
    mock_modules = {
        "boot.loader.grub": Scanner("boot.loader.grub"),
        "security.pam": Scanner("security.pam"),
        "experimental.feature": Scanner("experimental.feature", default_enabled=False),
    }

    filtered = ScannerFilter().filter(mock_modules)
    assert "boot.loader.grub" in filtered
    assert "security.pam" in filtered
    assert "experimental.feature" not in filtered

    filtered_enable = ScannerFilter.from_raw(enable=["experimental.feature"]).filter(
        mock_modules
    )
    assert "experimental.feature" in filtered_enable

    filtered_disable = ScannerFilter.from_raw(disable=["boot.loader.grub"]).filter(
        mock_modules
    )
    assert "boot.loader.grub" not in filtered_disable
    assert "security.pam" in filtered_disable

    filtered_only = ScannerFilter.from_raw(only=["security.*"]).filter(mock_modules)
    assert list(filtered_only.keys()) == ["security.pam"]


def test_validate_patterns_invalid_module():
    mock_modules = {"boot.loader.grub": Scanner("boot.loader.grub")}

    with pytest.raises(InvalidModuleError) as exc_info:
        ScannerFilter.from_raw(disable=["non_existent_module"]).filter(mock_modules)

    assert "non_existent_module" in str(exc_info.value)


def test_print_modules_table(capsys):
    from nix_scribe.cli.modules_view import print_modules_table

    sample = {"programs.git": Scanner("programs.git")}
    print_modules_table(modules=sample)
    captured = capsys.readouterr()
    assert "Discovered Modules" in captured.out or "Module Name" in captured.out
    assert "programs.git" in captured.out


def test_print_modules_tree(capsys):
    from nix_scribe.cli.modules_view import print_modules_tree

    sample = {"programs.git": Scanner("programs.git")}
    print_modules_tree(modules=sample)
    captured = capsys.readouterr()
    assert "nix-scribe Modules" in captured.out or "Modules Tree" in captured.out
    assert "git" in captured.out


def test_scanner_default_enabled_false():
    mock_modules = {
        "virtualisation": Scanner("virtualisation", default_enabled=False),
        "virtualisation.docker": Scanner("virtualisation.docker"),
    }

    filtered_default = ScannerFilter().filter(mock_modules)
    assert "virtualisation" not in filtered_default
    assert "virtualisation.docker" in filtered_default

    filtered_enabled = ScannerFilter.from_raw(enable=["virtualisation"]).filter(
        mock_modules
    )
    assert "virtualisation" in filtered_enabled
    assert "virtualisation.docker" in filtered_enabled


def test_scanner_signature_analysis():
    s_zero = Scanner("test.zero")

    @s_zero.scanner()
    def scan_zero():
        return None

    assert s_zero.signature is not None
    assert s_zero.signature.requested_types == frozenset()

    s_ctx = Scanner("test.ctx")

    @s_ctx.scanner()
    def scan_ctx(context: SystemContext):
        return None

    assert s_ctx.signature is not None
    assert s_ctx.signature.requested_types == frozenset({SystemContext})

    s_claims = Scanner("test.claims")

    @s_claims.scanner()
    def scan_claims(context: SystemContext, claims: ClaimRegistry | None = None):
        return None

    assert s_claims.signature is not None
    assert s_claims.signature.requested_types == frozenset(
        {SystemContext, ClaimRegistry}
    )

    s_state = Scanner("test.state")

    @s_state.scanner()
    def scan_state(state: ScanState):
        return None

    assert s_state.signature is not None
    assert s_state.signature.requested_types == frozenset({ScanState})

    s_unannotated = Scanner("test.unannotated")

    @s_unannotated.scanner()
    def scan_unannotated(context, state):
        return None

    assert s_unannotated.signature is not None
    assert s_unannotated.signature.requested_types == frozenset(
        {SystemContext, ScanState}
    )

    s_state.scan = None
    assert s_state.signature is None


def test_presence_scanner_markers_conflicts_and_owner(tmp_path):
    from nix_scribe.lib.nix_module import NixModule, option
    from nix_scribe.lib.registry import presence_scanner

    class Demo(NixModule, prefix="services.demo"):
        enable: bool = option()

    sc = presence_scanner(
        "services.demo",
        Demo,
        binaries=("demo-bin",),
        units=("demo.service",),
        unit_mode="exists",
        conflict_units=("other.service",),
        mask_units=("demo.service",),
    )
    assert sc.owner_module == __name__

    ctx = SystemContext(tmp_path)
    assert sc.scan(ctx) is None

    bin_path = tmp_path / "usr/bin/demo-bin"
    bin_path.parent.mkdir(parents=True)
    bin_path.touch()
    mod = sc.scan(SystemContext(tmp_path))
    assert isinstance(mod, Demo)
    assert mod.enable is True

    # Conflict unit suppresses detection even when marker exists.
    wants = tmp_path / "etc/systemd/system/multi-user.target.wants/other.service"
    unit = tmp_path / "usr/lib/systemd/system/other.service"
    unit.parent.mkdir(parents=True)
    unit.write_text("[Unit]\n")
    wants.parent.mkdir(parents=True)
    wants.symlink_to("/usr/lib/systemd/system/other.service")
    assert sc.scan(SystemContext(tmp_path)) is None

    # Masked unit suppresses detection even without conflict.
    wants.unlink()
    mask = tmp_path / "etc/systemd/system/demo.service"
    mask.symlink_to("/dev/null")
    assert sc.scan(SystemContext(tmp_path)) is None
