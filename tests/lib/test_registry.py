import pytest

from nix_scribe.lib.claims import ClaimRegistry
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.registry import Scanner, ScannerRegistry
from nix_scribe.lib.state import ScanState


@pytest.fixture(autouse=True)
def reset_registry():
    ScannerRegistry().reset()
    yield
    ScannerRegistry().reset()


def test_singleton_instance():
    r1 = ScannerRegistry()
    r2 = ScannerRegistry()
    assert r1 is r2


def test_module_registration():
    registry = ScannerRegistry()
    mod = Scanner("test.dummy.mod")
    assert registry.get_all()["test.dummy.mod"] == mod


def test_parse_patterns():
    registry = ScannerRegistry()
    assert registry._parse_patterns(["boot.*", "security.pam,networking"]) == [
        "boot.*",
        "security.pam",
        "networking",
    ]
    assert registry._parse_patterns(None) == []


def test_scanner_filter_object():
    from nix_scribe.lib.registry import ScannerFilter

    spec = ScannerFilter.from_raw(
        enable=["boot.kernel"], disable=["networking.*"], only=["boot.*"]
    )
    assert spec.enable == ("boot.kernel",)
    assert spec.disable == ("networking.*",)
    assert spec.only == ("boot.*",)

    assert spec.is_active("boot.kernel", is_default_blacklisted=True) is True
    assert spec.is_active("networking", is_default_blacklisted=False) is False
    assert spec.is_active("programs.bash", is_default_blacklisted=False) is False


def test_is_match():
    registry = ScannerRegistry()
    assert registry.is_match("boot.loader.grub", ["boot.*"]) is True
    assert registry.is_match("boot.loader.grub", ["boot.loader.grub"]) is True
    assert registry.is_match("security.pam", ["boot.*"]) is False


def test_filter_modules_default_and_disable():
    registry = ScannerRegistry()
    mock_modules = {
        "boot.loader.grub": Scanner("boot.loader.grub"),
        "security.pam": Scanner("security.pam"),
        "experimental.feature": Scanner("experimental.feature"),
    }

    registry.default_blacklist = {"experimental.*"}

    filtered = registry.filter(modules=mock_modules)
    assert "boot.loader.grub" in filtered
    assert "security.pam" in filtered
    assert "experimental.feature" not in filtered

    filtered_enable = registry.filter(
        modules=mock_modules, enable=["experimental.feature"]
    )
    assert "experimental.feature" in filtered_enable

    filtered_disable = registry.filter(
        modules=mock_modules, disable=["boot.loader.grub"]
    )
    assert "boot.loader.grub" not in filtered_disable
    assert "security.pam" in filtered_disable

    filtered_only = registry.filter(modules=mock_modules, only=["security.*"])
    assert list(filtered_only.keys()) == ["security.pam"]


def test_validate_patterns_invalid_module():
    from nix_scribe.lib.registry import InvalidModuleError

    registry = ScannerRegistry()
    mock_modules = {"boot.loader.grub": Scanner("boot.loader.grub")}

    with pytest.raises(InvalidModuleError) as exc_info:
        registry.filter(modules=mock_modules, disable=["non_existent_module"])

    assert "non_existent_module" in str(exc_info.value)


def test_print_modules_table(capsys):
    from nix_scribe.cli.modules_view import print_modules_table

    sample = {"programs.git": Scanner("programs.git", register=False)}
    print_modules_table(modules=sample)
    captured = capsys.readouterr()
    assert "Discovered Modules" in captured.out or "Module Name" in captured.out
    assert "programs.git" in captured.out


def test_print_modules_tree(capsys):
    from nix_scribe.cli.modules_view import print_modules_tree

    sample = {"programs.git": Scanner("programs.git", register=False)}
    print_modules_tree(modules=sample)
    captured = capsys.readouterr()
    assert "nix-scribe Modules" in captured.out or "Modules Tree" in captured.out
    assert "git" in captured.out


def test_scanner_registration():
    scanner = Scanner("programs.git", description="Git version control")
    assert scanner.name == "programs.git"
    assert scanner.description == "Git version control"
    assert ScannerRegistry().get_all()["programs.git"] == scanner


def test_scanner_default_enabled_false():
    registry = ScannerRegistry()
    mock_modules = {
        "virtualisation": Scanner("virtualisation", default_enabled=False),
        "virtualisation.docker": Scanner("virtualisation.docker"),
    }

    filtered_default = registry.filter(modules=mock_modules)
    assert "virtualisation" not in filtered_default
    assert "virtualisation.docker" in filtered_default

    filtered_enabled = registry.filter(modules=mock_modules, enable=["virtualisation"])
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
