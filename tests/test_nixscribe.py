import logging
from dataclasses import dataclass
from io import StringIO
from unittest.mock import MagicMock

import pytest
from rich.console import Console

from nix_scribe.cli.ui import build_artifacts_tree, build_scanners_tree, print_summary
from nix_scribe.export import (
    ClassicExporter,
    NixRenderer,
    SystemConfiguration,
)
from nix_scribe.lib.asset import Asset
from nix_scribe.lib.claims import Claim, ClaimRegistry, PackageClaim
from nix_scribe.lib.context import ElevationRequest
from nix_scribe.lib.nix_module import NixModule, option
from nix_scribe.lib.packages import (
    DiscoveredPackage,
    InstallReason,
    PackageState,
    ResolvedPackage,
)
from nix_scribe.lib.scanner import Scanner, ScannerPhase
from nix_scribe.lib.state import ScanState
from nix_scribe.modules.nixos.programs.git import Git
from nix_scribe.nixscribe import NixScribe
from nix_scribe.scanners.environment.system_packages import system_packages


def test_nixscribe_injection():
    dummy_module = Scanner("test.dummy")
    modules = {"test.dummy": dummy_module}

    script = NixScribe(scanners=modules)

    assert script.scanners == modules
    assert "test.dummy" in script.results
    assert script.results["test.dummy"] is None
    assert script.results == script.state.results
    assert script.config is None


def test_nixscribe_scan_module_claims_packages():
    git_pkg = ResolvedPackage(
        "git", DiscoveredPackage("git", "debian", InstallReason.EXPLICIT)
    )
    curl_pkg = ResolvedPackage(
        "curl", DiscoveredPackage("curl", "debian", InstallReason.EXPLICIT)
    )

    class GitContract(NixModule, prefix="programs.git", claims={"git"}):
        enable: bool = option()

    mod = Scanner("programs.git")

    @mod.scanner()
    def scan(context) -> GitContract:
        return GitContract(enable=True)

    script = NixScribe(scanners={"programs.git": mod})
    script.context.packages = PackageState(packages=[git_pkg, curl_pkg])

    cfg = script.scan()

    assert cfg.get(("programs", "git", "enable")).value is True
    assert script.state.claims.is_claimed(PackageClaim("git"))
    assert script.state.claims.claimed_by(PackageClaim("git")) == frozenset(
        {"programs.git"}
    )
    assert not script.state.claims.is_claimed(PackageClaim("curl"))


def test_nixscribe_system_packages_claims_integration():
    git_pkg = ResolvedPackage(
        "git", DiscoveredPackage("git", "debian", InstallReason.EXPLICIT)
    )
    curl_pkg = ResolvedPackage(
        "curl", DiscoveredPackage("curl", "debian", InstallReason.EXPLICIT)
    )

    git_mod = Scanner("programs.git")

    @git_mod.scanner()
    def scan_git(context) -> Git:
        return Git(enable=True)

    script = NixScribe(
        scanners={
            "programs.git": git_mod,
            "environment.system_packages": system_packages,
        },
    )
    script.context.packages = PackageState(packages=[git_pkg, curl_pkg])

    cfg = script.scan()

    assert ("environment", "systemPackages") in cfg
    assert script.state.claims.is_claimed(PackageClaim("git"))
    assert not script.state.claims.is_claimed(PackageClaim("curl"))

    sys_cfg = cfg.subtree(("environment",))
    output = NixRenderer().render_configuration(sys_cfg)

    assert "curl" in output
    assert "git" not in output

    assets = cfg.all_assets()
    assert len(assets) == 1
    assert "Claimed packages:" in assets[0].content
    assert "git # from debian:git (claimed by programs.git)" in assets[0].content


def test_nixscribe_scan_progress_and_debug_logging(tmp_path, caplog):
    class DummyContract(NixModule, prefix="programs.dummy"):
        enable: bool = option()

    dummy_mod = Scanner("test.dummy")

    @dummy_mod.scanner()
    def scan(context) -> DummyContract:
        return DummyContract(enable=True)

    script = NixScribe(
        scanners={"test.dummy": dummy_mod},
        root_path=tmp_path,
    )

    with caplog.at_level(logging.DEBUG):
        cfg = script.scan()

    assert isinstance(cfg, SystemConfiguration)
    assert "Scanned test.dummy" in caplog.text
    assert "Starting nix-scribe system scan..." in caplog.text
    assert "Finished system scan in" in caplog.text
    assert cfg.get(("programs", "dummy", "enable")).value is True


def test_nixscribe_scan_module_elevation_pause():
    dummy_mod = Scanner("test.restricted")

    @dummy_mod.scanner()
    def scan(context):
        raise ElevationRequest("/etc/shadow", "Requires root")

    prompt_mock = MagicMock(return_value=False)
    observer = MagicMock()
    script = NixScribe(
        scanners={"test.restricted": dummy_mod},
        prompt_sudo=prompt_mock,
    )

    script.scan(observer=observer)

    observer.on_pause.assert_called_once()
    observer.on_resume.assert_called_once()
    prompt_mock.assert_called_once_with("test.restricted", "/etc/shadow")
    assert script.results["test.restricted"] is None


def test_nixscribe_scan_module_elevation_verifies_sudo_while_paused(monkeypatch):
    events = []
    dummy_mod = Scanner("test.restricted")

    @dummy_mod.scanner()
    def scan(context):
        if not context.use_sudo:
            raise ElevationRequest("/etc/polkit-1/rules.d", "Permission denied.")
        return None

    class RecordingObserver:
        def on_scanner_start(self, scanner_name):
            pass

        def on_scanner_done(self, scanner_name):
            pass

        def on_pause(self):
            events.append("pause")

        def on_resume(self):
            events.append("resume")

    def prompt_sudo(scanner_name, path):
        events.append(("prompt", scanner_name, path))
        return True

    script = NixScribe(
        scanners={"test.restricted": dummy_mod},
        prompt_sudo=prompt_sudo,
    )

    def fake_verify_sudo():
        events.append("verify_sudo")
        script.context.use_sudo = True
        return True

    monkeypatch.setattr(script.context, "verify_sudo", fake_verify_sudo)

    script.scan(observer=RecordingObserver())

    assert events == [
        "pause",
        ("prompt", "test.restricted", "/etc/polkit-1/rules.d"),
        "verify_sudo",
        "resume",
    ]


def test_ui_print_summary(tmp_path):
    output_path = tmp_path / "nix-config"
    log_file = output_path / "nix-scribe.log"
    log_file.parent.mkdir(parents=True, exist_ok=True)
    log_file.write_text("log content", encoding="utf-8")
    (output_path / "pre_existing_stale.txt").write_text(
        "stale artifact", encoding="utf-8"
    )

    string_io = StringIO()
    console = Console(file=string_io, force_terminal=False, color_system=None)

    script = NixScribe(
        scanners={},
        root_path=tmp_path,
    )
    pkg = ResolvedPackage(
        "curl", DiscoveredPackage("curl", "arch", InstallReason.EXPLICIT)
    )
    script.context.packages = PackageState(packages=[pkg])
    script.state.claims.add(PackageClaim("curl"), by="test.configured")

    print_summary(
        console,
        context=script.context,
        claims=script.state.claims,
        configured=["test.configured"],
        skipped=["test.skipped"],
        total_duration=1.23,
        output_path=output_path,
        written_paths=[output_path / "configuration.nix"],
        log_file=log_file,
    )

    output = string_io.getvalue()
    assert "nix-scribe generation complete" in output
    assert "Target OS:" in output
    assert "1 configured, 1 skipped" in output
    assert "Packages:" in output
    assert "1 resolved" in output
    assert "1 claimed" in output
    assert "Artifacts:" in output
    assert "2 files written to" in output
    assert "nix-scribe.log" in output
    assert "pre_existing_stale.txt" not in output


def test_ui_print_summary_verbose_shows_trees(tmp_path):
    output_path = tmp_path / "nix-config"
    log_file = output_path / "nix-scribe.log"
    log_file.parent.mkdir(parents=True, exist_ok=True)
    log_file.write_text("log content", encoding="utf-8")

    string_io = StringIO()
    console = Console(file=string_io, force_terminal=False, color_system=None)

    script = NixScribe(
        scanners={},
        root_path=tmp_path,
    )

    print_summary(
        console,
        context=script.context,
        claims=script.state.claims,
        configured=["test.configured"],
        skipped=["test.skipped"],
        total_duration=1.23,
        output_path=output_path,
        written_paths=[output_path / "configuration.nix"],
        log_file=log_file,
        verbose=True,
    )

    output = string_io.getvalue()
    assert "test" in output
    assert "configured" in output
    assert "configuration.nix" in output
    assert "nix-scribe.log" in output


def test_ui_build_scanners_tree():
    assert build_scanners_tree([]) == "[yellow]0 configured[/yellow]"

    tree = build_scanners_tree(
        [
            "boot.kernel",
            "boot.loader.systemd-boot",
            "networking.networkmanager",
            "users.users",
        ]
    )
    assert "4 configured" in tree.label
    assert len(tree.children) == 3


def test_ui_build_artifacts_tree():
    assert build_artifacts_tree([]) == "[dim]None[/dim]"

    tree = build_artifacts_tree(
        [
            "configuration.nix",
            "networking/default.nix",
            "networking/networkmanager.nix",
            "users/default.nix",
        ]
    )
    assert "4 files generated" in tree.label
    assert len(tree.children) == 3


def test_nixscribe_single_stage_nix_module(tmp_path):
    class GitModule(NixModule, prefix="programs.git", claims={"git"}):
        """Git configuration"""

        enable: bool = option()
        lfs_enable: bool = option(path="lfs.enable", claims={"git-lfs"})

    git_scanner = Scanner("programs.git")

    @git_scanner.scanner()
    def scan_git(context) -> GitModule | None:
        mod = GitModule(enable=True, lfs_enable=True)
        mod.add_asset(Asset("git-info.txt", "git asset"))
        return mod

    git_pkg = ResolvedPackage(
        "git", DiscoveredPackage("git", "debian", InstallReason.EXPLICIT)
    )
    lfs_pkg = ResolvedPackage(
        "git-lfs", DiscoveredPackage("git-lfs", "debian", InstallReason.EXPLICIT)
    )
    curl_pkg = ResolvedPackage(
        "curl", DiscoveredPackage("curl", "debian", InstallReason.EXPLICIT)
    )

    out_dir = tmp_path / "nix-out"
    script = NixScribe(
        scanners={
            "programs.git": git_scanner,
            "environment.system_packages": system_packages,
        },
        root_path=tmp_path,
    )
    script.context.packages = PackageState(packages=[git_pkg, lfs_pkg, curl_pkg])

    cfg = script.scan()
    ClassicExporter().export(cfg).write(out_dir)

    git_mod = script.results["programs.git"]
    assert isinstance(git_mod, GitModule)
    assert cfg.sources["programs.git"] == "Git configuration"
    assert any(a.target_filename == "git-info.txt" for a in cfg.all_assets())
    assert (out_dir / "git-info.txt").exists()

    assert script.state.claims.is_claimed(PackageClaim("git"))
    assert script.state.claims.is_claimed(PackageClaim("git-lfs"))
    assert not script.state.claims.is_claimed(PackageClaim("curl"))


def test_nixscribe_empty_module_discarded_by_engine():
    git_pkg = ResolvedPackage(
        "git", DiscoveredPackage("git", "debian", InstallReason.EXPLICIT)
    )

    class EmptyContract(NixModule, prefix="programs.empty", claims={"git"}):
        enable: bool = option()
        unconfigured: str = option()

    empty_mod = Scanner("programs.empty")

    @empty_mod.scanner()
    def scan(context) -> EmptyContract:
        return EmptyContract()

    script = NixScribe(scanners={"programs.empty": empty_mod})
    script.context.packages = PackageState(packages=[git_pkg])

    cfg = script.scan()

    assert script.results["programs.empty"] is None
    assert not cfg
    assert not script.state.claims.is_claimed(PackageClaim("git"))


def test_nixscribe_scan_is_deterministic_and_captures_metadata(tmp_path):
    (tmp_path / "etc").mkdir()
    (tmp_path / "etc" / "hostname").write_text("workstation\n")

    class SampleMod(NixModule, prefix="services.sample"):
        enable: bool = option()
        port: int = option()

    scanner = Scanner("services.sample")

    @scanner.scanner()
    def scan(context) -> SampleMod:
        return SampleMod(enable=True, port=8080)

    first = NixScribe(scanners={"services.sample": scanner}, root_path=tmp_path).scan()
    second = NixScribe(scanners={"services.sample": scanner}, root_path=tmp_path).scan()

    assert first.metadata.hostname == "workstation"
    assert second.options == first.options
    assert second.sources == first.sources
    assert second.assets == first.assets
    assert second.metadata == first.metadata


def test_nixscribe_scan_state_passes_claims_and_results_to_late_scanner():
    @dataclass(frozen=True, slots=True)
    class FakeClaim(Claim):
        key: str

    class ProducerContract(
        NixModule,
        prefix="services.producer",
        claims={"producer-pkg", FakeClaim("shared-resource")},
    ):
        enable: bool = option()

    class ConsumerContract(NixModule, prefix="services.consumer"):
        seen_claimed: bool = option()
        seen_producer: bool = option()

    producer = Scanner("services.producer", phase=ScannerPhase.NORMAL)

    @producer.scanner()
    def scan_producer(context) -> ProducerContract:
        return ProducerContract(enable=True)

    consumer = Scanner("services.consumer", phase=ScannerPhase.LATE)

    @consumer.scanner()
    def scan_consumer(context, state) -> ConsumerContract:
        seen = state.get(ProducerContract)
        if seen is not None:
            with pytest.raises(AttributeError, match="read-only"):
                seen.enable = False
        return ConsumerContract(
            seen_claimed=state.claims.is_claimed(FakeClaim("shared-resource")),
            seen_producer=seen is not None,
        )

    pkg = ResolvedPackage(
        "producer-pkg",
        DiscoveredPackage("producer-pkg", "debian", InstallReason.EXPLICIT),
    )
    script = NixScribe(
        scanners={
            "services.producer": producer,
            "services.consumer": consumer,
        }
    )
    script.context.packages = PackageState(packages=[pkg])

    cfg = script.scan()
    assert script.state.claims.is_claimed(PackageClaim("producer-pkg"))
    assert script.state.claims.is_claimed(FakeClaim("shared-resource"))
    assert script.state.claims.claimed_by(FakeClaim("shared-resource")) == frozenset(
        {"services.producer"}
    )
    assert cfg.get(("services", "consumer", "seen_claimed")).value is True
    assert cfg.get(("services", "consumer", "seen_producer")).value is True


def test_nixscribe_empty_module_skips_resource_claims():
    @dataclass(frozen=True, slots=True)
    class FakeClaim(Claim):
        key: str

    class EmptyContract(
        NixModule,
        prefix="services.empty",
        claims={FakeClaim("should-not-register")},
    ):
        enable: bool = option()

    empty = Scanner("services.empty")

    @empty.scanner()
    def scan_empty(context) -> EmptyContract:
        return EmptyContract()

    script = NixScribe(scanners={"services.empty": empty})
    script.scan()

    assert not script.state.claims.is_claimed(FakeClaim("should-not-register"))
    assert script.state.get(EmptyContract) is None


def test_nixscribe_resets_scan_state_between_runs():
    @dataclass(frozen=True, slots=True)
    class RunClaim(Claim):
        run: int

    counter = {"n": 0}

    class RunContract(NixModule, prefix="services.run"):
        number: int = option()

    scanner = Scanner("services.run")

    @scanner.scanner()
    def scan_run(context) -> RunContract:
        counter["n"] += 1
        mod = RunContract(number=counter["n"])
        mod.claim(RunClaim(counter["n"]))
        return mod

    script = NixScribe(scanners={"services.run": scanner})
    script.scan()
    assert script.state.claims.is_claimed(RunClaim(1))
    assert not script.state.claims.is_claimed(RunClaim(2))

    script.scan()
    assert not script.state.claims.is_claimed(RunClaim(1))
    assert script.state.claims.is_claimed(RunClaim(2))


def test_nixscribe_zero_arg_and_selective_di_scanners():
    @dataclass(frozen=True, slots=True)
    class PortClaim(Claim):
        port: int

    class StaticContract(NixModule, prefix="services.static", claims={PortClaim(22)}):
        enable: bool = option()

    class ClaimsOnlyContract(NixModule, prefix="services.claims_only"):
        saw_22: bool = option()

    class StateOnlyContract(NixModule, prefix="services.state_only"):
        saw_static: bool = option()

    static_scanner = Scanner("services.static", phase=ScannerPhase.NORMAL)

    @static_scanner.scanner()
    def scan_static() -> StaticContract:
        return StaticContract(enable=True)

    claims_scanner = Scanner("services.claims_only", phase=ScannerPhase.LATE)

    @claims_scanner.scanner()
    def scan_claims(claims: ClaimRegistry) -> ClaimsOnlyContract:
        return ClaimsOnlyContract(saw_22=claims.is_claimed(PortClaim(22)))

    state_scanner = Scanner("services.state_only", phase=ScannerPhase.LATE)

    @state_scanner.scanner()
    def scan_state(state: ScanState) -> StateOnlyContract:
        return StateOnlyContract(saw_static=state.has(StaticContract))

    script = NixScribe(
        scanners={
            "services.static": static_scanner,
            "services.claims_only": claims_scanner,
            "services.state_only": state_scanner,
        }
    )
    cfg = script.scan()

    assert cfg.get(("services", "static", "enable")).value is True
    assert cfg.get(("services", "claims_only", "saw_22")).value is True
    assert cfg.get(("services", "state_only", "saw_static")).value is True


def test_nixscribe_package_claims_do_not_trigger_lazy_package_discovery():
    class GitContract(NixModule, prefix="programs.git", claims={"git"}):
        enable: bool = option()

    git_scanner = Scanner("programs.git")

    @git_scanner.scanner()
    def scan_git() -> GitContract:
        return GitContract(enable=True)

    script = NixScribe(scanners={"programs.git": git_scanner})
    script.scan()

    assert script.context._packages is None
    assert script.state.claims.is_claimed(PackageClaim("git"))
