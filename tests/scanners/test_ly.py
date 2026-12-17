from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.scanners.services.displayManager.ly import ly
from nix_scribe.tools.eval import NixEvalResult

ARCH_LY_CONFIG = """\
# Ly configuration
allow_empty_password = true
animation = matrix
animation_frame_delay = 5
animation_timeout_sec = 0
asterisk = *
auth_fails = 10
battery_id = null
auto_login_service = ly-autologin
auto_login_session = null
auto_login_user = null
bg = 0x00000000
fg = 0x00FFFFFF
bigclock = en
clock = %c
load = true
save = true
numlock = true
tty = 2
path = /usr/local/sbin:/usr/local/bin:/usr/bin
waylandsessions = /usr/share/wayland-sessions
xsessions = /usr/share/xsessions
xauth_cmd = /usr/bin/xauth
x_cmd = /usr/bin/X
setup_cmd = /etc/ly/setup.sh
shutdown_cmd = /sbin/shutdown -a now
restart_cmd = /sbin/shutdown -r now
term_reset_cmd = /usr/bin/tput reset
term_restore_cursor_cmd = /usr/bin/tput cnorm
brightness_up_cmd = /usr/bin/brightnessctl -q -n s +10%
brightness_down_cmd = /usr/bin/brightnessctl -q -n s 10%-
service_name = ly
"""


def _enable_template_unit(
    root: Path,
    template: str = "ly@.service",
    instance: str = "ly@tty2.service",
    wants_dir: str = "getty.target.wants",
) -> None:
    unit_dir = root / "usr" / "lib" / "systemd" / "system"
    unit_dir.mkdir(parents=True, exist_ok=True)
    (unit_dir / template).write_text("[Unit]\nDescription=Ly\n", encoding="utf-8")

    wants = root / "etc" / "systemd" / "system" / wants_dir
    wants.mkdir(parents=True, exist_ok=True)
    (wants / instance).symlink_to(f"/usr/lib/systemd/system/{template}")


def _enable_legacy_unit(root: Path, via_display_manager_alias: bool = True) -> None:
    unit_dir = root / "usr" / "lib" / "systemd" / "system"
    unit_dir.mkdir(parents=True, exist_ok=True)
    (unit_dir / "ly.service").write_text("[Unit]\nDescription=Ly\n", encoding="utf-8")

    sys_dir = root / "etc" / "systemd" / "system"
    sys_dir.mkdir(parents=True, exist_ok=True)
    if via_display_manager_alias:
        (sys_dir / "display-manager.service").symlink_to(
            "/usr/lib/systemd/system/ly.service"
        )
    else:
        wants = sys_dir / "multi-user.target.wants"
        wants.mkdir(parents=True, exist_ok=True)
        (wants / "ly.service").symlink_to("/usr/lib/systemd/system/ly.service")


def _write_config(root: Path, content: str) -> None:
    ly_dir = root / "etc" / "ly"
    ly_dir.mkdir(parents=True, exist_ok=True)
    (ly_dir / "config.ini").write_text(content, encoding="utf-8")


def test_ly_scanner_empty(tmp_path: Path) -> None:
    assert ly.scan(SystemContext(tmp_path)) is None


def test_ly_scanner_config_without_enabled_unit(tmp_path: Path) -> None:
    _write_config(tmp_path, ARCH_LY_CONFIG)
    assert ly.scan(SystemContext(tmp_path)) is None


def test_ly_scanner_legacy_display_manager_symlink(tmp_path: Path) -> None:
    _enable_legacy_unit(tmp_path, via_display_manager_alias=True)

    mod = ly.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.settings == {}
    assert mod.resolve_claims() == {"ly"}


def test_ly_scanner_legacy_wants_unit(tmp_path: Path) -> None:
    _enable_legacy_unit(tmp_path, via_display_manager_alias=False)

    mod = ly.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True


def test_ly_scanner_template_unit_arch(tmp_path: Path) -> None:
    _enable_template_unit(tmp_path, "ly@.service", "ly@tty2.service")

    mod = ly.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.resolve_claims() == {"ly"}


def test_ly_scanner_kmsconvt_template_unit(tmp_path: Path) -> None:
    _enable_template_unit(tmp_path, "ly-kmsconvt@.service", "ly-kmsconvt@tty2.service")

    mod = ly.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True


def test_ly_scanner_masked_template_instance(tmp_path: Path) -> None:
    _enable_template_unit(tmp_path, "ly@.service", "ly@tty2.service")
    (tmp_path / "etc" / "systemd" / "system" / "ly@tty2.service").symlink_to(
        "/dev/null"
    )

    assert ly.scan(SystemContext(tmp_path)) is None


def test_ly_scanner_parses_config_and_filters_managed_keys(tmp_path: Path) -> None:
    _enable_template_unit(tmp_path, "ly@.service", "ly@tty2.service")
    _write_config(tmp_path, ARCH_LY_CONFIG)

    mod = ly.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.resolve_claims() == {"ly"}
    assert mod.settings == {
        "allow_empty_password": True,
        "animation": "matrix",
        "animation_frame_delay": 5,
        "animation_timeout_sec": 0,
        "asterisk": "*",
        "auth_fails": 10,
        "battery_id": "null",
        "bg": "0x00000000",
        "fg": "0x00FFFFFF",
        "bigclock": "en",
        "clock": "%c",
        "load": True,
        "save": True,
        "numlock": True,
    }

    cfg = emit_config(mod, source="services.displayManager.ly", prefix=mod.prefix)
    assert cfg.get(("services", "displayManager", "ly", "enable")).value is True
    assert (
        cfg.get(("services", "displayManager", "ly", "settings", "animation")).value
        == "matrix"
    )
    assert (
        cfg.get(("services", "displayManager", "ly", "settings", "bg")).value
        == "0x00000000"
    )
    assert (
        cfg.get(("services", "displayManager", "ly", "settings", "numlock")).value
        is True
    )
    assert cfg.get(("services", "displayManager", "ly", "settings", "tty")) is None


@pytest.mark.nix_eval
def test_ly_evaluates_minimal(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _enable_template_unit(tmp_path, "ly@.service", "ly@tty2.service")

    mod = ly.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok


@pytest.mark.nix_eval
def test_ly_evaluates_with_config(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _enable_template_unit(tmp_path, "ly@.service", "ly@tty2.service")
    _write_config(tmp_path, ARCH_LY_CONFIG)

    mod = ly.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
