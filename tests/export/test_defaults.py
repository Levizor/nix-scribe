from __future__ import annotations

from io import StringIO
from pathlib import Path
from typing import Any

from rich.console import Console
from typer.testing import CliRunner

from nix_scribe.cli.main import app
from nix_scribe.cli.ui import print_summary
from nix_scribe.export import (
    DefaultsMode,
    NixRenderer,
    SystemConfiguration,
    filter_defaults,
    nix_call,
    nix_raw,
    nix_with_expr,
)
from nix_scribe.export.defaults import DEFAULT_COMMENT
from nix_scribe.lib.asset import Asset
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.nix_module import UNSET, NixModule, option
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.services.logind import Logind
from nix_scribe.modules.nixos.services.udisks2 import Udisks2
from nix_scribe.nixscribe import NixScribe

GENERIC_SYSTEM_ROOT = Path(__file__).parent.parent / "systems" / "generic"


def test_contract_nix_default_metadata_never_populates_attributes() -> None:
    class DemoMod(NixModule, prefix="services.demo"):
        enable: bool = option(nix_default=False)
        port: int = option(nix_default=8080)
        allowFrom: list[str] = option(nix_default=["localhost"])
        settings: dict[str, Any] = option(
            nix_default={"nested": {"flag": True}, "a.b": {"k": "v"}}
        )

    mod = DemoMod()
    assert mod.enable is None
    assert mod.port is None
    assert mod.allowFrom == []
    assert mod.settings == {}
    assert repr(UNSET) == "UNSET"
    assert not emit_config(mod)


def test_emitter_threads_scalar_list_and_freeform_dict_nix_defaults() -> None:
    logind_cfg = emit_config(
        Logind(settings_Login={"KillUserProcesses": False, "HandleLidSwitch": "ignore"})
    )
    kill_rec = logind_cfg.get(
        ("services", "logind", "settings", "Login", "KillUserProcesses")
    )
    lid_rec = logind_cfg.get(
        ("services", "logind", "settings", "Login", "HandleLidSwitch")
    )
    assert kill_rec is not None and kill_rec.nix_default is False
    assert lid_rec is not None and lid_rec.nix_default is UNSET

    udisks_cfg = emit_config(
        Udisks2(
            enable=True,
            settings={
                "udisks2.conf": {
                    "defaults": {"encryption": "luks2"},
                    "udisks2": {
                        "modules": ["*"],
                        "modules_load_preference": "ondemand",
                    },
                }
            },
        )
    )
    enc_rec = udisks_cfg.get(
        ("services", "udisks2", "settings", "udisks2.conf", "defaults", "encryption")
    )
    assert enc_rec is not None and enc_rec.nix_default == "luks2"

    stripped, matched = filter_defaults(udisks_cfg, mode=DefaultsMode.KEEP_ENABLE)
    assert {r.path for r in matched} == {
        ("services", "udisks2", "settings", "udisks2.conf", "defaults", "encryption"),
        ("services", "udisks2", "settings", "udisks2.conf", "udisks2", "modules"),
        (
            "services",
            "udisks2",
            "settings",
            "udisks2.conf",
            "udisks2",
            "modules_load_preference",
        ),
    }
    assert ("services", "udisks2", "enable") in stripped
    assert len(stripped.options) == 1


def test_system_configuration_merge_adopts_nix_default() -> None:
    cfg_a = SystemConfiguration()
    cfg_a.set_option(("console", "keyMap"), "us", source="scanner.a")
    cfg_b = SystemConfiguration()
    cfg_b.set_option(("console", "keyMap"), "us", source="scanner.b", nix_default="us")

    conflicts = cfg_a.merge(cfg_b)
    assert conflicts == []
    rec = cfg_a.get(("console", "keyMap"))
    assert rec is not None and rec.nix_default == "us"

    # Existing non-UNSET default is kept if another merge provides a different one
    cfg_c = SystemConfiguration()
    cfg_c.set_option(("console", "keyMap"), "us", source="scanner.c", nix_default="fr")
    cfg_a.merge(cfg_c)
    rec_after = cfg_a.get(("console", "keyMap"))
    assert rec_after is not None and rec_after.nix_default == "us"


def test_filter_defaults_strip_comment_keep_and_strict_bool() -> None:
    cfg = SystemConfiguration()
    cfg.sources["console.console"] = "Console"
    cfg.sources["services.tailscale"] = "Tailscale"
    cfg.sources["services.demo"] = "Demo"
    cfg.sources["services.udisks2"] = "Udisks2"

    cfg.set_option(
        ("console", "keyMap"), "us", source="console.console", nix_default="us"
    )
    cfg.set_option(
        ("services", "tailscale", "port"),
        41641,
        source="services.tailscale",
        nix_default=41641,
    )
    cfg.set_option(
        ("services", "tailscale", "enable"),
        True,
        source="services.tailscale",
        nix_default=False,
    )
    # Strict bool vs int: integers must not match booleans
    cfg.set_option(
        ("services", "demo", "flag"), 1, source="services.demo", nix_default=True
    )
    cfg.set_option(
        ("services", "demo", "count"), True, source="services.demo", nix_default=1
    )
    cfg.set_option(
        ("services", "demo", "zero"), False, source="services.demo", nix_default=0
    )
    cfg.set_option(
        ("services", "demo", "off"), 0, source="services.demo", nix_default=False
    )
    cfg.set_option(("services", "demo", "undeclared"), "val", source="services.demo")
    cfg.set_option(
        ("services", "udisks2", "settings", "udisks2.conf", "defaults", "encryption"),
        "luks2",
        source="services.udisks2",
        nix_default="luks2",
    )
    cfg.set_option(
        ("services", "udisks2", "mountOnMedia"),
        True,
        source="services.udisks2",
        nix_default=False,
    )

    kept_cfg, kept_matched = filter_defaults(cfg, mode=DefaultsMode.KEEP)
    assert kept_cfg is cfg
    assert kept_matched == []

    stripped_cfg, stripped_matched = filter_defaults(cfg, mode=DefaultsMode.STRIP)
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
    assert ("services", "demo", "undeclared") in stripped_cfg
    assert (
        "services",
        "udisks2",
        "settings",
        "udisks2.conf",
        "defaults",
        "encryption",
    ) not in stripped_cfg
    assert ("services", "udisks2", "mountOnMedia") in stripped_cfg

    commented_cfg, commented_matched = filter_defaults(cfg, mode=DefaultsMode.COMMENT)
    assert len(commented_matched) == 3
    keymap_rec = commented_cfg.get(("console", "keyMap"))
    assert keymap_rec is not None
    assert keymap_rec.comment == DEFAULT_COMMENT
    assert keymap_rec.nix_default == "us"
    assert "console.console" in commented_cfg.sources
    rendered = NixRenderer().render_configuration(commented_cfg)
    assert f"# {DEFAULT_COMMENT}" in rendered


def test_filter_defaults_keep_enable_vs_strip() -> None:
    cfg = SystemConfiguration()
    cfg.sources["boot.loader.grub"] = "GRUB"
    cfg.sources["networking.firewall"] = "Firewall"
    cfg.sources["security.sudo"] = "Sudo"
    cfg.sources["services.pipewire"] = "PipeWire"
    cfg.sources["console.console"] = "Console"
    cfg.sources["services.tailscale"] = "Tailscale"

    cfg.set_option(
        ("boot", "loader", "grub", "timeoutStyle"),
        "menu",
        source="boot.loader.grub",
        nix_default="menu",
    )
    cfg.set_option(
        ("networking", "firewall", "enable"),
        True,
        source="networking.firewall",
        nix_default=True,
    )
    cfg.set_option(
        ("security", "sudo", "enable"),
        True,
        source="security.sudo",
        nix_default=True,
    )
    cfg.set_option(
        ("services", "pipewire", "alsa", "enable"),
        False,
        source="services.pipewire",
        nix_default=False,
    )
    cfg.set_option(
        ("console", "keyMap"), "us", source="console.console", nix_default="us"
    )
    cfg.set_option(
        ("services", "tailscale", "port"),
        41641,
        source="services.tailscale",
        nix_default=41641,
    )

    # Default mode of filter_defaults is KEEP_ENABLE
    ke_cfg, ke_matched = filter_defaults(cfg)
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
        cfg, mode=DefaultsMode.KEEP_ENABLE
    )
    assert set(ke_explicit_cfg.options) == set(ke_cfg.options)
    assert {r.path for r in ke_explicit_matched} == {r.path for r in ke_matched}

    # STRIP mode removes matching .enable defaults as well
    stripped_cfg, stripped_matched = filter_defaults(cfg, mode=DefaultsMode.STRIP)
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
    cfg = SystemConfiguration()
    cfg.sources["console.console"] = "Console"
    cfg.sources["services.demo"] = "Demo"

    cfg.set_option(
        ("console", "keyMap"),
        "us",
        comment="explicitly configured in vconsole.conf",
        source="console.console",
        nix_default="us",
    )
    cfg.set_option(
        ("services", "demo", "shell"),
        nix_raw("pkgs.bash"),
        source="services.demo",
        nix_default="pkgs.bash",
    )
    cfg.set_option(
        ("services", "demo", "pkg"),
        nix_call("builtins.readFile", "x"),
        source="services.demo",
        nix_default="pkgs.foo",
    )
    cfg.set_option(
        ("services", "demo", "list"),
        nix_with_expr("pkgs", ["a"]),
        source="services.demo",
        nix_default=["a"],
    )
    cfg.set_option(
        ("services", "demo", "conflicted"),
        "same",
        source="services.demo",
        nix_default="same",
    )
    cfg.set_option(("services", "demo", "conflicted"), "other", source="other.scanner")

    stripped, matched = filter_defaults(cfg, mode=DefaultsMode.STRIP)
    assert matched == []
    assert ("console", "keyMap") in stripped
    assert ("services", "demo", "shell") in stripped
    assert ("services", "demo", "pkg") in stripped
    assert ("services", "demo", "list") in stripped
    assert ("services", "demo", "conflicted") in stripped

    commented, c_matched = filter_defaults(cfg, mode=DefaultsMode.COMMENT)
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
    cfg = SystemConfiguration()
    cfg.sources["console.console"] = "Console"
    cfg.sources["services.tailscale"] = "Tailscale"
    cfg.set_option(
        ("console", "keyMap"), "us", source="console.console", nix_default="us"
    )
    cfg.set_option(
        ("services", "tailscale", "port"),
        41641,
        source="services.tailscale",
        nix_default=41641,
    )
    cfg.add_asset(Asset("tailscale.txt", "note"), source="services.tailscale")

    stripped, matched = filter_defaults(cfg, mode=DefaultsMode.STRIP)
    assert len(matched) == 2
    assert "console.console" not in stripped.sources
    assert "services.tailscale" in stripped.sources


def test_nixscribe_defaults_mode_custom_contract_and_summary(tmp_path: Path) -> None:
    class ConsoleMod(NixModule, prefix="console"):
        keyMap: str = option(nix_default="us")

    class SudoMod(NixModule, prefix="security.sudo"):
        enable: bool = option(nix_default=True)
        wheelNeedsPassword: bool = option(nix_default=True)

    # Third-party custom NixModule outside nix_scribe.modules.nixos also works seamlessly
    class CustomPluginMod(NixModule, prefix="services.customPlugin"):
        enable: bool = option(nix_default=False)
        workers: int = option(nix_default=4)
        settings: dict[str, Any] = option(nix_default={"mode": "auto"})

    console_scanner = Scanner("console.console", description="Console settings")

    @console_scanner.scanner()
    def scan_console(context: SystemContext) -> ConsoleMod:
        return ConsoleMod(keyMap="us")

    sudo_scanner = Scanner("security.sudo", description="Sudo settings")

    @sudo_scanner.scanner()
    def scan_sudo(context: SystemContext) -> SudoMod:
        return SudoMod(enable=True, wheelNeedsPassword=True)

    custom_scanner = Scanner("services.custom_plugin", description="Custom plugin")

    @custom_scanner.scanner()
    def scan_custom(context: SystemContext) -> CustomPluginMod:
        return CustomPluginMod(
            enable=True,
            workers=4,
            settings={"mode": "auto", "host": "0.0.0.0"},
        )

    modules = {
        "console.console": console_scanner,
        "security.sudo": sudo_scanner,
        "services.custom_plugin": custom_scanner,
    }

    # Default mode is KEEP_ENABLE: preserves .enable, strips other defaults
    scribe_default = NixScribe(scanners=modules, root_path=tmp_path)
    assert scribe_default.defaults_mode == DefaultsMode.KEEP_ENABLE
    cfg_default = scribe_default.scan()
    assert ("security", "sudo", "enable") in cfg_default
    assert ("security", "sudo", "wheelNeedsPassword") not in cfg_default
    assert ("console", "keyMap") not in cfg_default
    assert ("services", "customPlugin", "enable") in cfg_default
    assert ("services", "customPlugin", "workers") not in cfg_default
    assert ("services", "customPlugin", "settings", "mode") not in cfg_default
    assert ("services", "customPlugin", "settings", "host") in cfg_default
    assert scribe_default.configured_scanners == [
        "security.sudo",
        "services.custom_plugin",
    ]
    assert scribe_default.skipped_scanners == ["console.console"]
    assert {r.path for r in scribe_default.stripped_defaults} == {
        ("console", "keyMap"),
        ("security", "sudo", "wheelNeedsPassword"),
        ("services", "customPlugin", "workers"),
        ("services", "customPlugin", "settings", "mode"),
    }

    scribe_strip = NixScribe(
        scanners={"console.console": console_scanner, "security.sudo": sudo_scanner},
        root_path=tmp_path,
        defaults_mode=DefaultsMode.STRIP,
    )
    cfg_strip = scribe_strip.scan()
    assert not cfg_strip.options
    assert "console.console" not in cfg_strip.sources
    assert "security.sudo" not in cfg_strip.sources
    assert scribe_strip.configured_scanners == []
    assert scribe_strip.skipped_scanners == ["console.console", "security.sudo"]
    assert {r.path for r in scribe_strip.stripped_defaults} == {
        ("console", "keyMap"),
        ("security", "sudo", "enable"),
        ("security", "sudo", "wheelNeedsPassword"),
    }

    scribe_comment = NixScribe(
        scanners={"console.console": console_scanner},
        root_path=tmp_path,
        defaults_mode=DefaultsMode.COMMENT,
    )
    cfg_comment = scribe_comment.scan()
    assert ("console", "keyMap") in cfg_comment
    comment_rec = cfg_comment.get(("console", "keyMap"))
    assert comment_rec is not None
    assert comment_rec.comment == DEFAULT_COMMENT
    assert scribe_comment.configured_scanners == ["console.console"]
    assert scribe_comment.stripped_defaults == []

    scribe_keep = NixScribe(
        scanners={"console.console": console_scanner},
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
        configured=scribe_strip.configured_scanners,
        skipped=scribe_strip.skipped_scanners,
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
