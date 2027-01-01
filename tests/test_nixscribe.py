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
from nix_scribe.lib.diagnostics import Diagnostics, Severity
from nix_scribe.lib.nix_module import NixModule, option
from nix_scribe.lib.packages import (
    DiscoveredPackage,
    InstallReason,
    PackageState,
    ResolvedPackage,
)
from nix_scribe.lib.scanner import Scanner, ScannerPhase
from nix_scribe.lib.state import PackageSummary, ScanState, ScanStatus, ScanSummary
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


def test_nixscribe_scan_module_elevation_declined_preserves_partial_work(
    tmp_path, monkeypatch
):
    from pathlib import Path

    etc = tmp_path / "etc"
    etc.mkdir()
    (etc / "public.conf").write_text("public\n", encoding="utf-8")
    (etc / "shadow").write_text("root:hash\n", encoding="utf-8")

    real_read_text = Path.read_text

    def selective_deny(self, encoding="utf-8"):
        if self.name == "shadow":
            raise PermissionError("denied")
        return real_read_text(self, encoding=encoding)

    monkeypatch.setattr(Path, "read_text", selective_deny)

    class PartialMod(NixModule, prefix="services.partial"):
        public_val: str = option()
        secret_val: str = option()

    partial_scanner = Scanner("services.partial")

    @partial_scanner.scanner()
    def scan_partial(context) -> PartialMod:
        return PartialMod(
            public_val=(context.read_file("/etc/public.conf") or "").strip(),
            secret_val=context.read_file("/etc/shadow"),
        )

    restricted_only = Scanner("services.restricted_only")

    @restricted_only.scanner()
    def scan_restricted(context) -> PartialMod | None:
        if context.read_file("/etc/shadow") is None:
            return None
        return PartialMod(secret_val="ok")

    observer = MagicMock()
    script = NixScribe(
        scanners={
            "services.partial": partial_scanner,
            "services.restricted_only": restricted_only,
        },
        root_path=tmp_path,
        use_sudo=False,
    )

    cfg = script.scan(observer=observer)

    # Readable data from services.partial is kept while services.restricted_only is marked PERMISSION_DENIED.
    assert cfg.get(("services", "partial", "public_val")).value == "public"
    assert script.configured_scanners == ["services.partial"]
    assert script.permission_denied_scanners == ["services.restricted_only"]
    assert script.skipped_scanners == []
    assert (
        script.records["services.restricted_only"].status
        == ScanStatus.PERMISSION_DENIED
    )
    assert any(
        d.code == "permission.denied" and d.path == "/etc/shadow"
        for d in script.diagnostics.warnings
    )


def test_nixscribe_scan_module_with_upfront_sudo_reads_restricted_file(
    tmp_path, monkeypatch
):
    import subprocess
    from pathlib import Path

    etc = tmp_path / "etc"
    etc.mkdir()
    (etc / "polkit.rules").write_text("allow\n", encoding="utf-8")

    class PolkitMod(NixModule, prefix="security.polkit"):
        rule: str = option()

    dummy_mod = Scanner("test.restricted")

    @dummy_mod.scanner()
    def scan(context) -> PolkitMod | None:
        content = context.read_file("/etc/polkit.rules")
        return PolkitMod(rule=content.strip()) if content else None

    script = NixScribe(
        scanners={"test.restricted": dummy_mod},
        root_path=tmp_path,
        use_sudo=True,
    )

    monkeypatch.setattr(
        Path,
        "read_text",
        lambda self, encoding="utf-8": (_ for _ in ()).throw(PermissionError("denied")),
    )
    monkeypatch.setattr(
        script.context,
        "_run_command",
        lambda cmd, text=False: subprocess.CompletedProcess(
            args=cmd, returncode=0, stdout="allow\n"
        ),
    )

    cfg = script.scan()
    assert cfg.get(("security", "polkit", "rule")).value == "allow"
    assert script.configured_scanners == ["test.restricted"]
    assert script.permission_denied_scanners == []


def test_nixscribe_strict_permission_error_marks_scanner_permission_denied(tmp_path):
    strict_scanner = Scanner("services.strict_denied")

    @strict_scanner.scanner()
    def scan(context) -> None:
        raise PermissionError(13, "denied", "/etc/secret.conf")

    script = NixScribe(
        scanners={"services.strict_denied": strict_scanner},
        root_path=tmp_path,
        use_sudo=False,
    )
    script.scan()

    assert script.permission_denied_scanners == ["services.strict_denied"]
    assert script.failed_scanners == []
    assert script.records["services.strict_denied"].denied_paths == (
        "/etc/secret.conf",
    )
    assert any(
        d.source == "services.strict_denied"
        and d.code == "permission.denied"
        and d.path == "/etc/secret.conf"
        for d in script.diagnostics.warnings
    )


def test_nixscribe_failed_scanner_and_diagnostics_di(tmp_path):
    class WarnMod(NixModule, prefix="services.warn"):
        enable: bool = option()

    warn_scanner = Scanner("services.warn")

    @warn_scanner.scanner()
    def scan_warn(diagnostics: Diagnostics) -> WarnMod:
        diagnostics.warn("warn.custom", "something could not be migrated")
        return WarnMod(enable=True)

    broken_scanner = Scanner("environment.system_packages")

    @broken_scanner.scanner()
    def scan_broken() -> None:
        raise RuntimeError("pkgmap database unavailable")

    script = NixScribe(
        scanners={
            "services.warn": warn_scanner,
            "environment.system_packages": broken_scanner,
        },
        root_path=tmp_path,
    )
    script.scan()

    assert script.configured_scanners == ["services.warn"]
    assert script.failed_scanners == ["environment.system_packages"]
    assert script.skipped_scanners == []
    assert script.records["environment.system_packages"].status == ScanStatus.FAILED
    assert (
        script.records["environment.system_packages"].error
        == "pkgmap database unavailable"
    )
    assert len(script.diagnostics.warnings) == 1
    assert script.diagnostics.warnings[0].source == "services.warn"
    assert len(script.diagnostics.errors) == 1
    assert script.diagnostics.errors[0].severity == Severity.ERROR
    assert script.diagnostics.errors[0].source == "environment.system_packages"


def test_ui_print_summary_does_not_discover_packages_or_prompt_and_shows_errors(
    tmp_path,
):
    from nix_scribe.lib.packages.managers.apt import AptManager

    (tmp_path / "var/lib/dpkg").mkdir(parents=True)
    (tmp_path / "var/lib/dpkg/status").write_text("", encoding="utf-8")

    script = NixScribe(
        scanners={},
        root_path=tmp_path,
        use_sudo=False,
        package_managers=[AptManager],
    )

    script.state.diagnostics.error(
        "scanner.failed",
        "pkgmap database unavailable",
        source="environment.system_packages",
    )
    script.state.diagnostics.warn(
        "permission.denied",
        "Permission denied accessing /etc/shadow",
        source="users.users",
    )
    script.state.record_result(
        "services.openssh",
        Git(enable=True),
        status=ScanStatus.CONFIGURED,
    )
    script.state.record_result("console.console", None, status=ScanStatus.NOT_DETECTED)
    script.state.record_result(
        "security.sudo", None, status=ScanStatus.PERMISSION_DENIED
    )
    script.state.record_result(
        "environment.system_packages",
        None,
        status=ScanStatus.FAILED,
        error="pkgmap database unavailable",
    )

    # build_summary() performs zero I/O: unprobed package managers stay None.
    summary = script.build_summary(duration=0.42)
    snap = script.context.snapshot()
    assert snap.packages is None
    assert snap.package_managers is None
    assert summary.package_managers is None
    buf = StringIO()
    console = Console(file=buf, width=200, force_terminal=False, color_system=None)
    print_summary(console, summary, output_path=tmp_path)
    out = buf.getvalue()
    assert "nix-scribe generation completed with errors" in out
    assert "Package Manager:" not in out
    assert "1 permission denied" in out
    assert "1 failed" in out
    assert "Errors:" in out
    assert "pkgmap database unavailable" in out
    assert "Warnings:" in out
    assert "Permission denied accessing /etc/shadow" in out

    # Once package_managers has been probed, snapshot() and build_summary() reflect it.
    assert [pm.name for pm in script.context.package_managers] == ["apt"]
    summary_after = script.build_summary(duration=0.42)
    assert summary_after.package_managers == ("apt",)
    buf_after = StringIO()
    print_summary(
        Console(file=buf_after, width=200, force_terminal=False, color_system=None),
        summary_after,
        output_path=tmp_path,
    )
    out_after = buf_after.getvalue()
    assert "Package Manager:" in out_after
    assert "apt" in out_after


@pytest.mark.parametrize(
    ("case", "extra_args", "expected_code"),
    [
        ("raised", [], 1),
        ("diag_error", [], 1),
        ("warn", [], 0),
        ("warn", ["--strict"], 1),
        ("denied", ["--strict"], 1),
    ],
)
def test_cli_exit_codes(tmp_path, monkeypatch, case, extra_args, expected_code):
    from pathlib import Path

    from typer.testing import CliRunner

    from nix_scribe.cli.main import app

    root = tmp_path / "root"
    (root / "etc").mkdir(parents=True)
    (root / "etc/secret").write_text("x", encoding="utf-8")
    out_dir = tmp_path / "out"

    scanner = Scanner(f"services.{case}")
    if case == "raised":
        scanner.scanner()(lambda: (_ for _ in ()).throw(RuntimeError("broken db")))
    elif case == "diag_error":
        scanner.scanner()(
            lambda diagnostics: diagnostics.error("custom.err", "fatal issue") and None
        )
    elif case == "warn":
        scanner.scanner()(
            lambda diagnostics: diagnostics.warn("warn.note", "minor caveat") and None
        )
    else:
        real_read = Path.read_text
        monkeypatch.setattr(
            Path,
            "read_text",
            lambda self, encoding="utf-8": (
                (_ for _ in ()).throw(PermissionError("denied"))
                if self.name == "secret"
                else real_read(self, encoding=encoding)
            ),
        )
        scanner.scanner()(lambda context: context.read_file("/etc/secret") and None)

    monkeypatch.setattr(
        "nix_scribe.cli.main.ScannerLoader.discover",
        lambda self: {scanner.name: scanner},
    )
    res = CliRunner().invoke(
        app,
        [
            str(root),
            "-o",
            str(out_dir),
            "--no-log-file",
            "--confirm",
            "--no-sudo",
            *extra_args,
        ],
    )
    assert res.exit_code == expected_code
    assert (out_dir / "configuration.nix").exists()


def test_nixscribe_status_transitions_and_preserves_failed_and_denied(tmp_path):
    from nix_scribe.export import DefaultsMode

    class DefaultOnly(NixModule, prefix="services.default_only"):
        flag: bool = option(nix_default=True)

    class SecretOnly(NixModule, prefix="services.secret_only"):
        token: str = option(secret=True)

    s_def = Scanner("services.default_only")
    s_def.scanner()(lambda: DefaultOnly(flag=True))

    s_sec = Scanner("services.secret_only")
    s_sec.scanner()(lambda: SecretOnly(token="secret"))

    s_fail = Scanner("services.fail")
    s_fail.scanner()(lambda: (_ for _ in ()).throw(RuntimeError("boom")))

    s_none = Scanner("services.none")
    s_none.scanner()(lambda: None)

    script = NixScribe(
        scanners={
            "services.default_only": s_def,
            "services.secret_only": s_sec,
            "services.fail": s_fail,
            "services.none": s_none,
        },
        root_path=tmp_path,
        defaults_mode=DefaultsMode.STRIP,
        secrets_handler="strip",
    )
    script.scan()

    assert script.records["services.default_only"].status == ScanStatus.ALL_DEFAULTS
    assert script.records["services.secret_only"].status == ScanStatus.SECRETS_STRIPPED
    assert script.records["services.fail"].status == ScanStatus.FAILED
    assert script.records["services.none"].status == ScanStatus.NOT_DETECTED
    assert set(script.skipped_scanners) == {
        "services.default_only",
        "services.secret_only",
        "services.none",
    }
    assert script.failed_scanners == ["services.fail"]


def test_nixscribe_merge_conflict_emits_diagnostic_and_redacts_secret(tmp_path):
    class SharedA(NixModule, prefix="services.shared"):
        token: str = option(secret=True)

    class SharedB(NixModule, prefix="services.shared"):
        token: str = option(secret=True)

    class DefaultContract(NixModule, prefix="services.defonly"):
        port: int = option(nix_default=80)

    s_a = Scanner("services.a")
    s_a.scanner()(lambda: SharedA(token="secret-a"))
    s_b = Scanner("services.b")
    s_b.scanner()(lambda: SharedB(token="secret-b"))
    s_d = Scanner("services.defonly")
    s_d.scanner()(lambda: DefaultContract(port=80))

    script = NixScribe(
        scanners={"services.a": s_a, "services.b": s_b, "services.defonly": s_d},
        root_path=tmp_path,
    )
    script.scan()

    conflict_diags = [
        d for d in script.diagnostics.warnings if d.code == "config.conflict"
    ]
    assert len(conflict_diags) == 1
    assert conflict_diags[0].source == "services.b"
    assert "<redacted>" in conflict_diags[0].message
    assert "secret-b" not in conflict_diags[0].message
    assert script.records["services.defonly"].status == ScanStatus.ALL_DEFAULTS
    assert script.records["services.b"].status != ScanStatus.ALL_DEFAULTS


def test_nixscribe_users_keeps_accounts_when_shadow_denied(tmp_path, monkeypatch):
    from pathlib import Path

    from nix_scribe.scanners.users.users import users_module

    etc = tmp_path / "etc"
    etc.mkdir()
    (etc / "passwd").write_text(
        "root:x:0:0:root:/root:/bin/bash\n"
        "alice:x:1000:1000:Alice:/home/alice:/bin/bash\n",
        encoding="utf-8",
    )
    (etc / "group").write_text("alice:x:1000:\n", encoding="utf-8")
    (etc / "shadow").write_text("alice:$6$hash:19000:0:99999:7:::\n", encoding="utf-8")

    real_read_text = Path.read_text

    def deny_shadow(self, encoding="utf-8"):
        if self.name == "shadow":
            raise PermissionError("denied")
        return real_read_text(self, encoding=encoding)

    monkeypatch.setattr(Path, "read_text", deny_shadow)

    script = NixScribe(
        scanners={"users.users": users_module},
        root_path=tmp_path,
        use_sudo=False,
    )
    cfg = script.scan()

    assert cfg.get(("users", "users", "alice", "isNormalUser")).value is True
    assert ("users", "users", "alice", "hashedPassword") not in cfg
    assert script.configured_scanners == ["users.users"]
    assert any(
        d.code == "permission.denied" and d.path == "/etc/shadow"
        for d in script.diagnostics.warnings
    )


def test_nixscribe_flatpak_private_home_does_not_taint_system_packages(
    tmp_path, monkeypatch
):
    from pathlib import Path

    from nix_scribe.lib.packages.managers.apt import AptManager
    from nix_scribe.lib.packages.managers.flatpak import FlatpakManager
    from nix_scribe.lib.packages.resolver import PackageResolver

    (tmp_path / "var/lib/dpkg").mkdir(parents=True)
    (tmp_path / "var/lib/dpkg/status").write_text(
        "Package: curl\nStatus: install ok installed\nPriority: optional\n"
        "Section: web\nVersion: 8.0\n\n",
        encoding="utf-8",
    )
    (tmp_path / "var/lib/apt").mkdir(parents=True)
    (tmp_path / "var/lib/apt/extended_states").write_text(
        "Package: curl\nAuto-Installed: 0\n\n",
        encoding="utf-8",
    )
    (tmp_path / "home/private").mkdir(parents=True)

    real_stat = Path.stat

    def deny_private_home(self):
        if "private" in self.parts:
            raise PermissionError("denied")
        return real_stat(self)

    monkeypatch.setattr(Path, "stat", deny_private_home)

    class StubResolver(PackageResolver):
        def resolve(self, package):
            return ResolvedPackage("curl", package)

        def resolve_many(self, packages):
            return [ResolvedPackage("curl", p) for p in packages], []

    script = NixScribe(
        scanners={"environment.system_packages": system_packages},
        root_path=tmp_path,
        use_sudo=False,
        package_managers=[AptManager, FlatpakManager],
        package_resolver=StubResolver(),
    )
    cfg = script.scan()

    assert ("environment", "systemPackages") in cfg
    assert script.configured_scanners == ["environment.system_packages"]
    assert script.permission_denied_scanners == []
    assert not script.diagnostics.has_warnings


def test_nixscribe_system_packages_resolver_failure_sets_failed(tmp_path):
    from nix_scribe.lib.packages.managers.apt import AptManager
    from nix_scribe.lib.packages.resolver import PackageResolver

    (tmp_path / "var/lib/dpkg").mkdir(parents=True)
    (tmp_path / "var/lib/dpkg/status").write_text(
        "Package: curl\nStatus: install ok installed\nPriority: optional\n"
        "Section: web\nVersion: 8.0\n\n",
        encoding="utf-8",
    )

    class FailingResolver(PackageResolver):
        def resolve(self, package):
            raise RuntimeError("file is not a database")

        def resolve_many(self, packages):
            raise RuntimeError("file is not a database")

    script = NixScribe(
        scanners={"environment.system_packages": system_packages},
        root_path=tmp_path,
        package_managers=[AptManager],
        package_resolver=FailingResolver(),
    )
    script.scan()

    assert script.failed_scanners == ["environment.system_packages"]
    assert script.skipped_scanners == []
    assert script.diagnostics.has_errors
    assert "file is not a database" in script.diagnostics.errors[0].message


def test_nixscribe_pre_scan_denial_records_diagnostic(tmp_path, monkeypatch):
    from pathlib import Path

    etc = tmp_path / "etc"
    etc.mkdir()
    (etc / "os-release").write_text("ID=debian\n", encoding="utf-8")

    monkeypatch.setattr(
        Path,
        "read_text",
        lambda self, encoding="utf-8": (_ for _ in ()).throw(PermissionError("denied")),
    )

    script = NixScribe(
        scanners={},
        root_path=tmp_path,
        use_sudo=False,
    )
    script.scan()

    assert any(
        d.source == "nix-scribe" and d.path == "/etc/os-release"
        for d in script.diagnostics.warnings
    )


def test_cli_resolve_sudo_lazy_and_flag_behavior(monkeypatch):
    from nix_scribe.cli.main import _resolve_sudo

    console = Console(file=StringIO(), force_terminal=False, color_system=None)
    monkeypatch.setattr("nix_scribe.cli.main.os.geteuid", lambda: 1000)

    prompt_mock = MagicMock(return_value=True)
    verify_mock = MagicMock(return_value=True)
    pause_mock = MagicMock()
    resume_mock = MagicMock()
    monkeypatch.setattr("nix_scribe.cli.main.prompt_for_sudo", prompt_mock)
    monkeypatch.setattr("nix_scribe.cli.main.verify_sudo", verify_mock)

    # --no-sudo disables both upfront sudo and lazy prompting.
    assert _resolve_sudo(console, sudo=False, auto_confirm=False) == (False, None)
    prompt_mock.assert_not_called()
    verify_mock.assert_not_called()

    # --sudo verifies upfront without prompting or registering a lazy callback.
    assert _resolve_sudo(console, sudo=True, auto_confirm=False) == (True, None)
    prompt_mock.assert_not_called()
    verify_mock.assert_called_once()

    # Default returns a lazy callback without prompting upfront.
    verify_mock.reset_mock()
    use_sudo, on_sudo_needed = _resolve_sudo(
        console,
        sudo=None,
        auto_confirm=False,
        on_pause=pause_mock,
        on_resume=resume_mock,
    )
    assert use_sudo is False
    assert on_sudo_needed is not None
    prompt_mock.assert_not_called()
    verify_mock.assert_not_called()

    # Invoking the lazy callback pauses progress, prompts with the denied path, verifies, and resumes.
    assert on_sudo_needed("/boot/efi/EFI") is True
    pause_mock.assert_called_once()
    resume_mock.assert_called_once()
    prompt_mock.assert_called_once_with(console, "/boot/efi/EFI", auto_confirm=False)
    verify_mock.assert_called_once()

    # Declining still resumes progress and does not invoke sudo.
    pause_mock.reset_mock()
    resume_mock.reset_mock()
    verify_mock.reset_mock()
    prompt_mock.return_value = False
    assert on_sudo_needed("/etc/shadow") is False
    pause_mock.assert_called_once()
    resume_mock.assert_called_once()
    verify_mock.assert_not_called()

    # Already root never prompts or invokes sudo.
    prompt_mock.reset_mock()
    verify_mock.reset_mock()
    monkeypatch.setattr("nix_scribe.cli.main.os.geteuid", lambda: 0)
    assert _resolve_sudo(console, sudo=None, auto_confirm=False) == (False, None)
    prompt_mock.assert_not_called()
    verify_mock.assert_not_called()


def test_ui_print_summary_collapses_permission_warnings_and_shows_sudo_hint(tmp_path):
    diags = Diagnostics()
    for path in (
        "/boot/efi/EFI",
        "/boot/efi/limine/limine.conf",
        "/boot/efi/limine.conf",
    ):
        diags.warn(
            "permission.denied",
            f"Permission denied accessing {path}",
            source="boot.loader.limine",
            path=path,
        )
    diags.warn(
        "permission.denied",
        "Permission denied accessing /etc/sudoers",
        source="security.sudo",
        path="/etc/sudoers",
    )
    diags.warn(
        "permission.denied",
        "Permission denied accessing /etc/sudoers.d",
        source="security.sudo",
        path="/etc/sudoers.d",
    )
    diags.warn(
        "permission.denied",
        "Permission denied accessing /etc/shadow",
        source="users.users",
        path="/etc/shadow",
    )

    summary = ScanSummary(
        root=tmp_path,
        configured=("security.sudo", "users.users"),
        permission_denied=("boot.loader.limine",),
        diagnostics=diags.items,
        duration=0.1,
    )

    buf = StringIO()
    console = Console(file=buf, width=200, force_terminal=False, color_system=None)
    print_summary(console, summary, output_path=tmp_path, use_sudo=False)
    out = buf.getvalue()
    assert (
        "boot.loader.limine: Permission denied accessing /boot/efi/EFI (+2 more paths)"
        in out
    )
    assert (
        "security.sudo: Permission denied accessing /etc/sudoers (+1 more path)" in out
    )
    assert "users.users: Permission denied accessing /etc/shadow" in out
    assert "Re-run with --sudo to read restricted files" in out

    # When sudo was already enabled, omit the --sudo hint; verbose shows every path uncollapsed.
    buf_v = StringIO()
    console_v = Console(file=buf_v, width=200, force_terminal=False, color_system=None)
    print_summary(console_v, summary, output_path=tmp_path, verbose=True, use_sudo=True)
    out_v = buf_v.getvalue()
    assert "Permission denied accessing /boot/efi/limine/limine.conf" in out_v
    assert "(+2 more paths)" not in out_v
    assert "Re-run with --sudo" not in out_v


def test_ui_print_summary_warnings_verbose_truncation_hints_and_pm_states(tmp_path):
    # Warning-only yellow panel + hint + markup escaping + Package Manager omitted when unprobed.
    warn_diags = Diagnostics()
    for i in range(7):
        warn_diags.warn(
            f"warn.{i}",
            f"issue [bracket] #{i}",
            source="services.test",
            hint="check config" if i == 0 else None,
        )

    buf = StringIO()
    console = Console(file=buf, width=200, force_terminal=False, color_system=None)
    print_summary(
        console,
        ScanSummary(
            root=tmp_path,
            configured=("services.test",),
            diagnostics=warn_diags.items,
            duration=0.1,
        ),
        output_path=tmp_path,
    )
    out = buf.getvalue()
    assert "nix-scribe generation complete (with warnings)" in out
    assert "Package Manager:" not in out
    assert "issue [bracket] #0 (check config)" in out
    assert "+2 more warnings" in out

    # Verbose mode shows all errors, escaped failed names, and Package Manager when probed empty.
    err_diags = Diagnostics()
    for i in range(12):
        err_diags.error(f"err.{i}", f"err msg {i}", source="services.[weird]")

    buf_v = StringIO()
    console_v = Console(file=buf_v, width=200, force_terminal=False, color_system=None)
    print_summary(
        console_v,
        ScanSummary(
            root=tmp_path,
            package_managers=(),
            configured=("services.ok",),
            skipped=("services.skip",),
            permission_denied=("services.denied",),
            failed=("services.[weird]",),
            diagnostics=err_diags.items,
            duration=0.2,
        ),
        output_path=tmp_path,
        verbose=True,
    )
    out_v = buf_v.getvalue()
    assert "Package Manager:" in out_v
    assert "None detected" in out_v
    assert "1 permission denied" in out_v
    assert "1 failed (services.[weird])" in out_v
    assert "err msg 11" in out_v
    assert "more errors" not in out_v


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

    summary = ScanSummary(
        root=tmp_path,
        configured=("test.configured",),
        skipped=("test.skipped",),
        packages=PackageSummary(
            resolved=1,
            explicit=1,
            preinstalled=0,
            claimed=1,
            unmapped=0,
        ),
        duration=1.23,
    )

    print_summary(
        console,
        summary,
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

    summary = ScanSummary(
        root=tmp_path,
        configured=("test.configured",),
        skipped=("test.skipped",),
        duration=1.23,
    )

    print_summary(
        console,
        summary,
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


def test_flatpak_home_probe_and_build_summary_never_trigger_lazy_sudo(
    tmp_path, monkeypatch
):
    from pathlib import Path

    from nix_scribe.lib.packages.managers.flatpak import FlatpakManager

    alice_home = tmp_path / "home" / "alice" / ".local" / "share" / "flatpak" / "app"
    alice_home.mkdir(parents=True)

    real_stat = Path.stat

    def deny_alice(self: Path, *args, **kwargs):
        if "alice" in self.parts:
            raise PermissionError("denied")
        return real_stat(self, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", deny_alice)

    git_scanner = Scanner("programs.git")
    git_scanner.scanner()(lambda: None)

    sudo_prompts: list[str] = []
    script = NixScribe(
        scanners={"programs.git": git_scanner},
        root_path=tmp_path,
        on_sudo_needed=lambda p: sudo_prompts.append(p) or True,
        package_managers=[FlatpakManager],
    )
    script.scan()

    # build_summary() stays zero-I/O and never probes package managers.
    assert script.context.snapshot().package_managers is None
    assert sudo_prompts == []
    assert script.diagnostics.warnings == ()

    # Explicitly probing FlatpakManager on an unreadable /home/alice also never prompts.
    assert script.context.package_managers == ()
    assert sudo_prompts == []


def test_shared_systemctl_denial_attributed_to_nix_scribe_not_first_scanner(
    tmp_path, monkeypatch
):
    import os
    from pathlib import Path

    from nix_scribe.lib.context import SystemContext

    secret_wants = tmp_path / "etc" / "systemd" / "system" / "secret.target.wants"
    secret_wants.mkdir(parents=True)

    real_listdir = os.listdir

    def deny_secret(path):
        if Path(path) == secret_wants:
            raise PermissionError("denied")
        return real_listdir(path)

    monkeypatch.setattr(os, "listdir", deny_secret)

    probe = Scanner("services.probe")

    @probe.scanner()
    def scan_probe(context: SystemContext):
        context.systemctl.is_enabled("probe.service")
        return None

    script = NixScribe(
        scanners={"services.probe": probe},
        root_path=tmp_path,
        use_sudo=False,
    )
    script.scan()

    # The first scanner calling context.systemctl stays NOT_DETECTED; denial goes to nix-scribe.
    assert script.records["services.probe"].status == ScanStatus.NOT_DETECTED
    assert script.records["services.probe"].denied_paths == ()
    assert any(
        d.source == "nix-scribe" and d.path == "/etc/systemd/system/secret.target.wants"
        for d in script.diagnostics.warnings
    )

    # use_sudo is read-only externally so caches cannot become stale via manual flips.
    with pytest.raises(AttributeError):
        script.context.use_sudo = True  # type: ignore[misc]
