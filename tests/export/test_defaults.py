from __future__ import annotations

import json
from io import StringIO
from pathlib import Path

import pytest
from rich.console import Console
from typer.testing import CliRunner

from nix_scribe.cli.main import app
from nix_scribe.cli.ui import print_summary
from nix_scribe.export import (
    DefaultsMode,
    NixRenderer,
    SystemConfiguration,
    filter_defaults,
    load_nixos_defaults,
    match_default,
    nix_call,
    nix_raw,
    nix_with_expr,
)
from nix_scribe.export.defaults import DEFAULT_COMMENT
from nix_scribe.lib.asset import Asset
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.nix_module import NixModule, option
from nix_scribe.lib.registry import Scanner
from nix_scribe.nixscribe import NixScribe

GENERIC_SYSTEM_ROOT = Path(__file__).parent.parent / "systems" / "generic"


def test_load_nixos_defaults_bundled_and_custom(tmp_path: Path) -> None:
    bundled = load_nixos_defaults()
    assert isinstance(bundled, dict)
    assert bundled["console.keyMap"] == "us"
    assert bundled["services.printing.allowFrom"] == ["localhost"]
    assert bundled["services.logind.settings.Login.KillUserProcesses"] is False
    assert bundled["services.tailscale.port"] == 41641
    assert bundled["hardware.bluetooth.powerOnBoot"] is True
    assert bundled["programs.ssh.forwardX11"] is False
    assert bundled["security.sudo.wheelNeedsPassword"] is True
    assert bundled["boot.plymouth.showDelay"] == 0
    assert (
        bundled['services.udisks2.settings."udisks2.conf".defaults.encryption']
        == "luks2"
    )
    # Conditional, cross-module, and dynamic <name> entries must be excluded
    assert "users.users.<name>.home" not in bundled
    assert "users.users.<name>.group" not in bundled
    assert "environment.variables.LANG" not in bundled
    assert "environment.variables.EDITOR" not in bundled
    assert 'networking.hosts."127.0.0.2"' not in bundled
    assert "services.avahi.settings.server.host-name" not in bundled
    assert not any("<name>" in k for k in bundled)
    assert not any(
        "/nix/store/" in str(k) or "/nix/store/" in str(v) for k, v in bundled.items()
    )

    # Returned copy must not mutate the cached bundled mapping
    bundled["console.keyMap"] = "fr"
    assert load_nixos_defaults()["console.keyMap"] == "us"

    custom_file = tmp_path / "custom.json"
    custom_file.write_text(json.dumps({"services.demo.port": 8080}), encoding="utf-8")
    assert load_nixos_defaults(custom_file) == {"services.demo.port": 8080}

    bad_file = tmp_path / "bad.json"
    bad_file.write_text("[1, 2, 3]", encoding="utf-8")
    with pytest.raises(ValueError, match="JSON object"):
        load_nixos_defaults(bad_file)


def test_match_default_exact_and_dotted_segments() -> None:
    defaults = {
        "console.keyMap": "us",
        'services.udisks2.settings."udisks2.conf".defaults.encryption': "luks2",
        'a."b.c"': "quoted",
        "a.b.c": "split",
    }

    assert match_default(("console", "keyMap"), defaults) == (True, "us")
    assert match_default(
        ("services", "udisks2", "settings", "udisks2.conf", "defaults", "encryption"),
        defaults,
    ) == (True, "luks2")
    # Dotted segment ("a", "b.c") and split path ("a", "b", "c") must never conflate
    assert match_default(("a", "b.c"), defaults) == (True, "quoted")
    assert match_default(("a", "b", "c"), defaults) == (True, "split")
    assert match_default(("a", "b.c"), {"a.b.c": "split"}) == (False, None)
    assert match_default(("a", "b", "c"), {'a."b.c"': "quoted"}) == (False, None)
    assert match_default(("users", "users", "alice", "uid"), defaults) == (False, None)
    assert match_default((), defaults) == (False, None)


def test_filter_defaults_strip_comment_keep_and_strict_bool() -> None:
    defaults = {
        "console.keyMap": "us",
        "services.tailscale.port": 41641,
        "services.demo.flag": True,
        "services.demo.count": 1,
        "services.demo.zero": 0,
        "services.demo.off": False,
        'services.udisks2.settings."udisks2.conf".defaults.encryption': "luks2",
    }

    cfg = SystemConfiguration()
    cfg.sources["console.console"] = "Console"
    cfg.sources["services.tailscale"] = "Tailscale"
    cfg.sources["services.demo"] = "Demo"
    cfg.sources["services.udisks2"] = "Udisks2"

    cfg.set_option(("console", "keyMap"), "us", source="console.console")
    cfg.set_option(
        ("services", "tailscale", "port"), 41641, source="services.tailscale"
    )
    cfg.set_option(
        ("services", "tailscale", "enable"), True, source="services.tailscale"
    )
    # Strict bool vs int: integers must not match booleans
    cfg.set_option(("services", "demo", "flag"), 1, source="services.demo")
    cfg.set_option(("services", "demo", "count"), True, source="services.demo")
    cfg.set_option(("services", "demo", "zero"), False, source="services.demo")
    cfg.set_option(("services", "demo", "off"), 0, source="services.demo")
    cfg.set_option(
        ("services", "udisks2", "settings", "udisks2.conf", "defaults", "encryption"),
        "luks2",
        source="services.udisks2",
    )
    cfg.set_option(
        ("services", "udisks2", "mountOnMedia"), True, source="services.udisks2"
    )

    kept_cfg, kept_matched = filter_defaults(
        cfg, mode=DefaultsMode.KEEP, defaults=defaults
    )
    assert kept_cfg is cfg
    assert kept_matched == []

    stripped_cfg, stripped_matched = filter_defaults(
        cfg, mode=DefaultsMode.STRIP, defaults=defaults
    )
    assert {r.path for r in stripped_matched} == {
        ("console", "keyMap"),
        ("services", "tailscale", "port"),
        ("services", "udisks2", "settings", "udisks2.conf", "defaults", "encryption"),
    }
    assert ("console", "keyMap") not in stripped_cfg
    assert "console.console" not in stripped_cfg.sources
    assert ("services", "tailscale", "port") not in stripped_cfg
    assert ("services", "tailscale", "enable") in stripped_cfg
    assert "services.tailscale" in stripped_cfg.sources
    assert ("services", "demo", "flag") in stripped_cfg
    assert ("services", "demo", "count") in stripped_cfg
    assert ("services", "demo", "zero") in stripped_cfg
    assert ("services", "demo", "off") in stripped_cfg
    assert (
        "services",
        "udisks2",
        "settings",
        "udisks2.conf",
        "defaults",
        "encryption",
    ) not in stripped_cfg
    assert ("services", "udisks2", "mountOnMedia") in stripped_cfg

    commented_cfg, commented_matched = filter_defaults(
        cfg, mode=DefaultsMode.COMMENT, defaults=defaults
    )
    assert len(commented_matched) == 3
    keymap_rec = commented_cfg.get(("console", "keyMap"))
    assert keymap_rec is not None
    assert keymap_rec.comment == DEFAULT_COMMENT
    assert "console.console" in commented_cfg.sources
    rendered = NixRenderer().render_configuration(commented_cfg)
    assert f"# {DEFAULT_COMMENT}" in rendered


def test_filter_defaults_keep_enable_vs_strip() -> None:
    defaults = {
        "boot.loader.grub.timeoutStyle": "menu",
        "networking.firewall.enable": True,
        "security.sudo.enable": True,
        "services.pipewire.alsa.enable": False,
        "console.keyMap": "us",
        "services.tailscale.port": 41641,
    }

    cfg = SystemConfiguration()
    cfg.sources["boot.loader.grub"] = "GRUB"
    cfg.sources["networking.firewall"] = "Firewall"
    cfg.sources["security.sudo"] = "Sudo"
    cfg.sources["services.pipewire"] = "PipeWire"
    cfg.sources["console.console"] = "Console"
    cfg.sources["services.tailscale"] = "Tailscale"

    cfg.set_option(
        ("boot", "loader", "grub", "timeoutStyle"), "menu", source="boot.loader.grub"
    )
    cfg.set_option(
        ("networking", "firewall", "enable"), True, source="networking.firewall"
    )
    cfg.set_option(("security", "sudo", "enable"), True, source="security.sudo")
    cfg.set_option(
        ("services", "pipewire", "alsa", "enable"), False, source="services.pipewire"
    )
    cfg.set_option(("console", "keyMap"), "us", source="console.console")
    cfg.set_option(
        ("services", "tailscale", "port"), 41641, source="services.tailscale"
    )

    # Default mode of filter_defaults is KEEP_ENABLE
    ke_cfg, ke_matched = filter_defaults(cfg, defaults=defaults)
    assert {r.path for r in ke_matched} == {
        ("boot", "loader", "grub", "timeoutStyle"),
        ("console", "keyMap"),
        ("services", "tailscale", "port"),
    }
    assert ("boot", "loader", "grub", "timeoutStyle") not in ke_cfg
    assert ("networking", "firewall", "enable") in ke_cfg
    assert ("security", "sudo", "enable") in ke_cfg
    assert ("services", "pipewire", "alsa", "enable") in ke_cfg
    assert ("console", "keyMap") not in ke_cfg
    assert ("services", "tailscale", "port") not in ke_cfg
    assert "boot.loader.grub" not in ke_cfg.sources
    assert "networking.firewall" in ke_cfg.sources
    assert "console.console" not in ke_cfg.sources
    assert "services.tailscale" not in ke_cfg.sources

    # Explicit KEEP_ENABLE matches default behavior
    ke_explicit_cfg, ke_explicit_matched = filter_defaults(
        cfg, mode=DefaultsMode.KEEP_ENABLE, defaults=defaults
    )
    assert set(ke_explicit_cfg.options) == set(ke_cfg.options)
    assert {r.path for r in ke_explicit_matched} == {r.path for r in ke_matched}

    # STRIP mode removes matching .enable defaults as well
    stripped_cfg, stripped_matched = filter_defaults(
        cfg, mode=DefaultsMode.STRIP, defaults=defaults
    )
    assert {r.path for r in stripped_matched} == {
        ("boot", "loader", "grub", "timeoutStyle"),
        ("networking", "firewall", "enable"),
        ("security", "sudo", "enable"),
        ("services", "pipewire", "alsa", "enable"),
        ("console", "keyMap"),
        ("services", "tailscale", "port"),
    }
    assert not stripped_cfg.options
    assert not stripped_cfg.sources


def test_filter_defaults_preserves_comments_conflicts_and_nix_exprs() -> None:
    defaults = {
        "console.keyMap": "us",
        "services.demo.shell": "pkgs.bash",
        "services.demo.pkg": "pkgs.foo",
        "services.demo.list": ["a"],
        "services.demo.conflicted": "same",
    }

    cfg = SystemConfiguration()
    cfg.sources["console.console"] = "Console"
    cfg.sources["services.demo"] = "Demo"

    cfg.set_option(
        ("console", "keyMap"),
        "us",
        comment="explicitly configured in vconsole.conf",
        source="console.console",
    )
    cfg.set_option(
        ("services", "demo", "shell"), nix_raw("pkgs.bash"), source="services.demo"
    )
    cfg.set_option(
        ("services", "demo", "pkg"),
        nix_call("builtins.readFile", "x"),
        source="services.demo",
    )
    cfg.set_option(
        ("services", "demo", "list"),
        nix_with_expr("pkgs", ["a"]),
        source="services.demo",
    )
    cfg.set_option(("services", "demo", "conflicted"), "same", source="services.demo")
    cfg.set_option(("services", "demo", "conflicted"), "other", source="other.scanner")

    stripped, matched = filter_defaults(cfg, mode=DefaultsMode.STRIP, defaults=defaults)
    assert matched == []
    assert ("console", "keyMap") in stripped
    assert ("services", "demo", "shell") in stripped
    assert ("services", "demo", "pkg") in stripped
    assert ("services", "demo", "list") in stripped
    assert ("services", "demo", "conflicted") in stripped

    commented, c_matched = filter_defaults(
        cfg, mode=DefaultsMode.COMMENT, defaults=defaults
    )
    assert [r.path for r in c_matched] == [
        ("console", "keyMap"),
        ("services", "demo", "conflicted"),
    ]
    rec = commented.get(("console", "keyMap"))
    assert rec is not None
    assert rec.comment == f"explicitly configured in vconsole.conf | {DEFAULT_COMMENT}"
    # NixExpr values remain untouched even in COMMENT mode
    shell_rec = commented.get(("services", "demo", "shell"))
    assert shell_rec is not None
    assert shell_rec.comment is None


def test_filter_defaults_drops_empty_source_but_keeps_source_with_asset() -> None:
    defaults = {
        "console.keyMap": "us",
        "services.tailscale.port": 41641,
    }
    cfg = SystemConfiguration()
    cfg.sources["console.console"] = "Console"
    cfg.sources["services.tailscale"] = "Tailscale"
    cfg.set_option(("console", "keyMap"), "us", source="console.console")
    cfg.set_option(
        ("services", "tailscale", "port"), 41641, source="services.tailscale"
    )
    cfg.add_asset(Asset("tailscale.txt", "note"), source="services.tailscale")

    stripped, matched = filter_defaults(cfg, mode=DefaultsMode.STRIP, defaults=defaults)
    assert len(matched) == 2
    assert "console.console" not in stripped.sources
    assert "services.tailscale" in stripped.sources


def test_nixscribe_defaults_mode_and_summary(tmp_path: Path) -> None:
    class ConsoleMod(NixModule, prefix="console"):
        keyMap: str = option()

    class SudoMod(NixModule, prefix="security.sudo"):
        enable: bool = option()
        wheelNeedsPassword: bool = option()

    console_scanner = Scanner("console.console", description="Console settings")

    @console_scanner.scanner()
    def scan_console(context: SystemContext) -> ConsoleMod:
        return ConsoleMod(keyMap="us")

    sudo_scanner = Scanner("security.sudo", description="Sudo settings")

    @sudo_scanner.scanner()
    def scan_sudo(context: SystemContext) -> SudoMod:
        return SudoMod(enable=True, wheelNeedsPassword=True)

    # Default mode is KEEP_ENABLE: preserves .enable, strips other defaults
    scribe_default = NixScribe(
        modules={"console.console": console_scanner, "security.sudo": sudo_scanner},
        root_path=tmp_path,
    )
    assert scribe_default.defaults_mode == DefaultsMode.KEEP_ENABLE
    cfg_default = scribe_default.scan()
    assert ("security", "sudo", "enable") in cfg_default
    assert ("security", "sudo", "wheelNeedsPassword") not in cfg_default
    assert ("console", "keyMap") not in cfg_default
    assert scribe_default.configured_modules == ["security.sudo"]
    assert scribe_default.skipped_modules == ["console.console"]
    assert {r.path for r in scribe_default.stripped_defaults} == {
        ("console", "keyMap"),
        ("security", "sudo", "wheelNeedsPassword"),
    }

    scribe_strip = NixScribe(
        modules={"console.console": console_scanner, "security.sudo": sudo_scanner},
        root_path=tmp_path,
        defaults_mode=DefaultsMode.STRIP,
    )
    cfg_strip = scribe_strip.scan()
    assert not cfg_strip.options
    assert "console.console" not in cfg_strip.sources
    assert "security.sudo" not in cfg_strip.sources
    assert scribe_strip.configured_modules == []
    assert scribe_strip.skipped_modules == ["console.console", "security.sudo"]
    assert {r.path for r in scribe_strip.stripped_defaults} == {
        ("console", "keyMap"),
        ("security", "sudo", "enable"),
        ("security", "sudo", "wheelNeedsPassword"),
    }

    scribe_comment = NixScribe(
        modules={"console.console": console_scanner},
        root_path=tmp_path,
        defaults_mode=DefaultsMode.COMMENT,
    )
    cfg_comment = scribe_comment.scan()
    assert ("console", "keyMap") in cfg_comment
    comment_rec = cfg_comment.get(("console", "keyMap"))
    assert comment_rec is not None
    assert comment_rec.comment == DEFAULT_COMMENT
    assert scribe_comment.configured_modules == ["console.console"]
    assert scribe_comment.stripped_defaults == []

    scribe_keep = NixScribe(
        modules={"console.console": console_scanner},
        root_path=tmp_path,
        defaults_mode=DefaultsMode.KEEP,
    )
    cfg_keep = scribe_keep.scan()
    assert ("console", "keyMap") in cfg_keep
    keep_rec = cfg_keep.get(("console", "keyMap"))
    assert keep_rec is not None
    assert keep_rec.comment is None
    assert scribe_keep.stripped_defaults == []

    buf = StringIO()
    console = Console(file=buf, force_terminal=False, color_system=None)
    print_summary(
        console,
        context=scribe_strip.context,
        configured=scribe_strip.configured_modules,
        skipped=scribe_strip.skipped_modules,
        total_duration=0.1,
        output_path=tmp_path,
        omitted_defaults=len(scribe_strip.stripped_defaults),
    )
    summary_text = buf.getvalue()
    assert "2 skipped (no non-default configuration)" in summary_text
    assert "3 default options omitted (use --defaults keep to include)" in summary_text


def test_cli_defaults_flag_modes(tmp_path: Path) -> None:
    runner = CliRunner()

    default_dir = tmp_path / "default"
    res_default = runner.invoke(
        app,
        [
            str(GENERIC_SYSTEM_ROOT),
            "-o",
            str(default_dir),
            "--flat",
            "--no-log-file",
            "--confirm",
            "-v",
            "0",
        ],
    )
    assert res_default.exit_code == 0, res_default.output
    default_nix = (default_dir / "configuration.nix").read_text(encoding="utf-8")
    assert "security.sudo.enable = true;" in default_nix
    assert "boot.loader.grub.timeoutStyle = " not in default_nix
    assert f"# {DEFAULT_COMMENT}" not in default_nix

    keep_enable_dir = tmp_path / "keep-enable"
    res_keep_enable = runner.invoke(
        app,
        [
            str(GENERIC_SYSTEM_ROOT),
            "-o",
            str(keep_enable_dir),
            "--flat",
            "--defaults",
            "keep-enable",
            "--no-log-file",
            "--confirm",
            "-v",
            "0",
        ],
    )
    assert res_keep_enable.exit_code == 0, res_keep_enable.output
    keep_enable_nix = (keep_enable_dir / "configuration.nix").read_text(
        encoding="utf-8"
    )
    assert keep_enable_nix == default_nix

    strip_dir = tmp_path / "strip"
    res_strip = runner.invoke(
        app,
        [
            str(GENERIC_SYSTEM_ROOT),
            "-o",
            str(strip_dir),
            "--flat",
            "--defaults",
            "strip",
            "--no-log-file",
            "--confirm",
            "-v",
            "0",
        ],
    )
    assert res_strip.exit_code == 0, res_strip.output
    strip_nix = (strip_dir / "configuration.nix").read_text(encoding="utf-8")
    assert "security.sudo.enable = true;" not in strip_nix
    assert "boot.loader.grub.timeoutStyle = " not in strip_nix

    comment_dir = tmp_path / "comment"
    res_comment = runner.invoke(
        app,
        [
            str(GENERIC_SYSTEM_ROOT),
            "-o",
            str(comment_dir),
            "--flat",
            "--defaults",
            "comment",
            "--no-log-file",
            "--confirm",
            "-v",
            "0",
        ],
    )
    assert res_comment.exit_code == 0, res_comment.output
    comment_nix = (comment_dir / "configuration.nix").read_text(encoding="utf-8")
    assert "security.sudo.enable = true;" in comment_nix
    assert f"# {DEFAULT_COMMENT}" in comment_nix

    keep_dir = tmp_path / "keep"
    res_keep = runner.invoke(
        app,
        [
            str(GENERIC_SYSTEM_ROOT),
            "-o",
            str(keep_dir),
            "--flat",
            "--defaults",
            "keep",
            "--no-log-file",
            "--confirm",
            "-v",
            "0",
        ],
    )
    assert res_keep.exit_code == 0, res_keep.output
    keep_nix = (keep_dir / "configuration.nix").read_text(encoding="utf-8")
    assert "security.sudo.enable = true;" in keep_nix
    assert 'boot.loader.grub.timeoutStyle = "menu";' in keep_nix
    assert f"# {DEFAULT_COMMENT}" not in keep_nix
