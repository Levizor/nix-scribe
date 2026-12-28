from collections.abc import Callable
from pathlib import Path

import pytest
from nix_scribe_tools.eval import NixEvalResult

from nix_scribe.export import AnnotatedExpr, NixRenderer
from nix_scribe.export.defaults import DefaultsMode, filter_defaults
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.scanners.boot.plymouth import plymouth

STOCK_PLYMOUTHD_CONF = """\
# Administrator customizations go in this file
#[Daemon]
#Theme=fade-in
"""

STOCK_PLYMOUTHD_DEFAULTS = """\
# Distribution defaults. Changes to this file will get overwritten during
# upgrades.
[Daemon]
Theme=bgrt
ShowDelay=0
DeviceTimeout=8
"""

CUSTOM_PLYMOUTHD_CONF = """\
[Daemon]
Theme=spinner
ShowDelay=0.5
DeviceTimeout=15
DeviceScale=2
"""


def _install_plymouth_unit(root: Path) -> None:
    unit_dir = root / "usr" / "lib" / "systemd" / "system"
    wants_dir = unit_dir / "sysinit.target.wants"
    wants_dir.mkdir(parents=True, exist_ok=True)
    (unit_dir / "plymouth-start.service").write_text("[Unit]\n", encoding="utf-8")
    (wants_dir / "plymouth-start.service").symlink_to(
        "/usr/lib/systemd/system/plymouth-start.service"
    )


def test_plymouth_scanner_empty(tmp_path: Path) -> None:
    assert plymouth.scan(SystemContext(tmp_path)) is None


def test_plymouth_scanner_masked_returns_none(tmp_path: Path) -> None:
    _install_plymouth_unit(tmp_path)
    bin_dir = tmp_path / "usr" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    (bin_dir / "plymouthd").write_text("", encoding="utf-8")

    etc_systemd = tmp_path / "etc" / "systemd" / "system"
    etc_systemd.mkdir(parents=True, exist_ok=True)
    (etc_systemd / "plymouth-start.service").symlink_to("/dev/null")

    assert plymouth.scan(SystemContext(tmp_path)) is None


def test_plymouth_scanner_custom_config(tmp_path: Path) -> None:
    etc_plymouth = tmp_path / "etc" / "plymouth"
    etc_plymouth.mkdir(parents=True)
    (etc_plymouth / "plymouthd.conf").write_text(
        CUSTOM_PLYMOUTHD_CONF, encoding="utf-8"
    )

    mod = plymouth.scan(SystemContext(tmp_path))

    assert mod is not None
    assert isinstance(mod.enable, AnnotatedExpr)
    assert mod.enable.value is True
    assert (
        mod.enable.comment
        == 'boot.plymouth.theme = "spinner"; # requires matching boot.plymouth.themePackages'
    )
    assert mod.showDelay == 0.5
    assert mod.extraConfig == "DeviceTimeout=15\nDeviceScale=2"
    assert mod.resolve_claims() == {"plymouth"}

    cfg = emit_config(mod, source="boot.plymouth", prefix=mod.prefix)
    enable_record = cfg.get(("boot", "plymouth", "enable"))
    assert enable_record is not None
    assert enable_record.value is True
    assert (
        enable_record.comment
        == 'boot.plymouth.theme = "spinner"; # requires matching boot.plymouth.themePackages'
    )
    assert cfg.get(("boot", "plymouth", "theme")) is None
    assert cfg.get(("boot", "plymouth", "showDelay")).value == 0.5
    assert (
        cfg.get(("boot", "plymouth", "extraConfig")).value
        == "DeviceTimeout=15\nDeviceScale=2"
    )

    rendered = NixRenderer().render_configuration(cfg)
    assert (
        '# boot.plymouth.theme = "spinner"; # requires matching boot.plymouth.themePackages'
        in rendered
    )
    assert "enable = true;" in rendered


def test_plymouth_scanner_stock_fedora_arch_defaults(tmp_path: Path) -> None:
    _install_plymouth_unit(tmp_path)

    etc_plymouth = tmp_path / "etc" / "plymouth"
    etc_plymouth.mkdir(parents=True)
    (etc_plymouth / "plymouthd.conf").write_text(STOCK_PLYMOUTHD_CONF, encoding="utf-8")

    share_plymouth = tmp_path / "usr" / "share" / "plymouth"
    share_plymouth.mkdir(parents=True)
    (share_plymouth / "plymouthd.defaults").write_text(
        STOCK_PLYMOUTHD_DEFAULTS, encoding="utf-8"
    )

    mod = plymouth.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.showDelay is None
    assert mod.extraConfig is None


def test_plymouth_scanner_ubuntu_alternatives_symlink(tmp_path: Path) -> None:
    sbin_dir = tmp_path / "usr" / "sbin"
    sbin_dir.mkdir(parents=True)
    (sbin_dir / "plymouthd").write_text("", encoding="utf-8")

    theme_dir = tmp_path / "usr" / "share" / "plymouth" / "themes" / "spinner"
    theme_dir.mkdir(parents=True)
    (theme_dir / "spinner.plymouth").write_text("[Plymouth Theme]\n", encoding="utf-8")

    etc_alt = tmp_path / "etc" / "alternatives"
    etc_alt.mkdir(parents=True)
    (etc_alt / "default.plymouth").symlink_to(
        "/usr/share/plymouth/themes/spinner/spinner.plymouth"
    )

    themes_root = tmp_path / "usr" / "share" / "plymouth" / "themes"
    (themes_root / "default.plymouth").symlink_to("/etc/alternatives/default.plymouth")

    mod = plymouth.scan(SystemContext(tmp_path))

    assert mod is not None
    assert isinstance(mod.enable, AnnotatedExpr)
    assert mod.enable.value is True
    assert (
        mod.enable.comment
        == 'boot.plymouth.theme = "spinner"; # requires matching boot.plymouth.themePackages'
    )
    assert mod.showDelay is None
    assert mod.extraConfig is None


def test_plymouth_scanner_etc_conf_overrides_alternatives(tmp_path: Path) -> None:
    theme_dir = tmp_path / "usr" / "share" / "plymouth" / "themes" / "spinner"
    theme_dir.mkdir(parents=True)
    (theme_dir / "spinner.plymouth").write_text("[Plymouth Theme]\n", encoding="utf-8")

    etc_alt = tmp_path / "etc" / "alternatives"
    etc_alt.mkdir(parents=True)
    (etc_alt / "default.plymouth").symlink_to(
        "/usr/share/plymouth/themes/spinner/spinner.plymouth"
    )

    etc_plymouth = tmp_path / "etc" / "plymouth"
    etc_plymouth.mkdir(parents=True)
    (etc_plymouth / "plymouthd.conf").write_text(
        "[Daemon]\nTheme=fade-in\n", encoding="utf-8"
    )

    mod = plymouth.scan(SystemContext(tmp_path))

    assert mod is not None
    assert isinstance(mod.enable, AnnotatedExpr)
    assert mod.enable.value is True
    assert (
        mod.enable.comment
        == 'boot.plymouth.theme = "fade-in"; # requires matching boot.plymouth.themePackages'
    )


def test_plymouth_scanner_default_device_timeout_omitted_and_int_delay(
    tmp_path: Path,
) -> None:
    etc_plymouth = tmp_path / "etc" / "plymouth"
    etc_plymouth.mkdir(parents=True)
    (etc_plymouth / "plymouthd.conf").write_text(
        "[Daemon]\nShowDelay=3\nDeviceTimeout=8\n",
        encoding="utf-8",
    )

    mod = plymouth.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.showDelay == 3
    assert isinstance(mod.showDelay, int)
    assert mod.extraConfig is None


@pytest.mark.parametrize("raw_delay", ["0", "0.0"])
def test_plymouth_scanner_default_show_delay_omitted(
    tmp_path: Path, raw_delay: str
) -> None:
    etc_plymouth = tmp_path / "etc" / "plymouth"
    etc_plymouth.mkdir(parents=True)
    (etc_plymouth / "plymouthd.conf").write_text(
        f"[Daemon]\nShowDelay={raw_delay}\n",
        encoding="utf-8",
    )

    mod = plymouth.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.showDelay == 0

    filtered, _ = filter_defaults(
        emit_config(mod, source="boot.plymouth", prefix=mod.prefix),
        mode=DefaultsMode.KEEP_ENABLE,
    )
    assert filtered.get(("boot", "plymouth", "showDelay")) is None


@pytest.mark.parametrize("raw_delay", ["-1", "abc", "nan", "inf", ""])
def test_plymouth_scanner_invalid_show_delay_ignored(
    tmp_path: Path, raw_delay: str
) -> None:
    etc_plymouth = tmp_path / "etc" / "plymouth"
    etc_plymouth.mkdir(parents=True)
    (etc_plymouth / "plymouthd.conf").write_text(
        f"[Daemon]\nTheme=bgrt\nShowDelay={raw_delay}\n",
        encoding="utf-8",
    )

    mod = plymouth.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.showDelay is None


def test_plymouth_scanner_malformed_ini_still_enables(tmp_path: Path) -> None:
    etc_plymouth = tmp_path / "etc" / "plymouth"
    etc_plymouth.mkdir(parents=True)
    (etc_plymouth / "plymouthd.conf").write_text("Theme=spinner\n", encoding="utf-8")

    mod = plymouth.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.showDelay is None
    assert mod.extraConfig is None


@pytest.mark.nix_eval
def test_plymouth_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    etc_plymouth = tmp_path / "etc" / "plymouth"
    etc_plymouth.mkdir(parents=True)
    (etc_plymouth / "plymouthd.conf").write_text(
        CUSTOM_PLYMOUTHD_CONF, encoding="utf-8"
    )

    mod = plymouth.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
