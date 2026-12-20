from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.export.expr import nix_raw
from nix_scribe.export.ir import SystemConfiguration
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.scanners.services.displayManager.regreet import regreet
from nix_scribe.scanners.services.greetd import greetd
from nix_scribe.tools.eval import NixEvalResult

UBUNTU_DEFAULT_CONFIG = """\
[terminal]
vt = 7

[default_session]
command = "/usr/sbin/agreety --cmd /bin/sh"
user = "_greetd"
"""

TUIGREET_AUTOLOGIN_CONFIG = """\
[terminal]
vt = 1
switch = false

[general]
source_profile = true

[default_session]
command = "/usr/bin/tuigreet --time --remember --cmd Hyprland"
user = "greeter"

[initial_session]
command = "Hyprland"
user = "alice"
"""

CAGE_REGREET_CONFIG = """\
[terminal]
vt = 1

[default_session]
command = "dbus-run-session cage -s -d -m last -- regreet"
user = "greeter"
"""

REGREET_TOML = """\
[background]
path = "/usr/share/backgrounds/login.jpg"
fit = "Cover"

[GTK]
application_prefer_dark_theme = true
cursor_theme_name = "Bibata-Modern-Classic"
font_name = "Inter Regular 14"
icon_theme_name = "Papirus-Dark"
theme_name = "Adwaita-dark"

[commands]
reboot = ["systemctl", "reboot"]
poweroff = ["systemctl", "poweroff"]
"""

REGREET_CSS = """\
window {
  background-color: #1e1e2e;
}
"""


def _enable_greetd_service(root: Path, *, via_alias: bool = True) -> None:
    unit_dir = root / "usr" / "lib" / "systemd" / "system"
    unit_dir.mkdir(parents=True, exist_ok=True)
    (unit_dir / "greetd.service").write_text(
        "[Unit]\nDescription=Greeter daemon\n", encoding="utf-8"
    )

    etc_systemd = root / "etc" / "systemd" / "system"
    if via_alias:
        etc_systemd.mkdir(parents=True, exist_ok=True)
        (etc_systemd / "display-manager.service").symlink_to(
            "/usr/lib/systemd/system/greetd.service"
        )
    else:
        wants_dir = etc_systemd / "graphical.target.wants"
        wants_dir.mkdir(parents=True, exist_ok=True)
        (wants_dir / "greetd.service").symlink_to(
            "/usr/lib/systemd/system/greetd.service"
        )


def _write_greetd_file(root: Path, filename: str, content: str) -> None:
    greetd_dir = root / "etc" / "greetd"
    greetd_dir.mkdir(parents=True, exist_ok=True)
    (greetd_dir / filename).write_text(content, encoding="utf-8")


def test_greetd_and_regreet_empty_root(tmp_path: Path) -> None:
    context = SystemContext(tmp_path)
    assert greetd.scan(context) is None
    assert regreet.scan(context) is None


def test_greetd_config_without_enabled_unit_returns_none(tmp_path: Path) -> None:
    _write_greetd_file(tmp_path, "config.toml", UBUNTU_DEFAULT_CONFIG)
    context = SystemContext(tmp_path)
    assert greetd.scan(context) is None
    assert regreet.scan(context) is None


def test_greetd_ubuntu_defaults_strip_vt_and_user_and_rewrite_agreety(
    tmp_path: Path,
) -> None:
    _enable_greetd_service(tmp_path, via_alias=True)
    _write_greetd_file(tmp_path, "config.toml", UBUNTU_DEFAULT_CONFIG)

    mod = greetd.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.useTextGreeter is True
    assert mod.restart is None
    assert mod.resolve_claims() == {"greetd"}
    assert mod.settings == {
        "default_session": {
            "command": nix_raw('"${pkgs.greetd}/bin/agreety --cmd /bin/sh"'),
        }
    }

    cfg = emit_config(mod, source="services.greetd", prefix=mod.prefix)
    assert cfg.all_arguments() == frozenset({"pkgs"})
    assert cfg.get(("services", "greetd", "enable")).value is True
    assert cfg.get(("services", "greetd", "useTextGreeter")).value is True
    assert cfg.get(("services", "greetd", "settings", "terminal", "vt")) is None
    assert (
        cfg.get(("services", "greetd", "settings", "default_session", "user")) is None
    )


def test_greetd_tuigreet_and_initial_session(tmp_path: Path) -> None:
    _enable_greetd_service(tmp_path, via_alias=False)
    _write_greetd_file(tmp_path, "config.toml", TUIGREET_AUTOLOGIN_CONFIG)

    mod = greetd.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.useTextGreeter is True
    assert mod.restart is None
    assert mod.resolve_claims() == {"greetd", "tuigreet"}
    assert mod.settings == {
        "terminal": {"switch": False},
        "general": {"source_profile": True},
        "default_session": {
            "command": nix_raw(
                '"${pkgs.tuigreet}/bin/tuigreet --time --remember --cmd Hyprland"'
            ),
        },
        "initial_session": {
            "command": "Hyprland",
            "user": "alice",
        },
    }


def test_greetd_custom_user_and_compositor_command_preserved(tmp_path: Path) -> None:
    _enable_greetd_service(tmp_path)
    _write_greetd_file(
        tmp_path,
        "config.toml",
        '[default_session]\ncommand = "sway --config /etc/greetd/sway-config"\nuser = "kiosk"\n',
    )

    mod = greetd.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.useTextGreeter is None
    assert mod.resolve_claims() == {"greetd"}
    assert mod.settings == {
        "default_session": {
            "command": "sway --config /etc/greetd/sway-config",
            "user": "kiosk",
        }
    }
    cfg = emit_config(mod, source="services.greetd", prefix=mod.prefix)
    assert cfg.all_arguments() == frozenset()


def test_greetd_dropin_overrides_restart_and_text_greeter(tmp_path: Path) -> None:
    _enable_greetd_service(tmp_path)
    _write_greetd_file(
        tmp_path,
        "config.toml",
        '[default_session]\ncommand = "custom-tui"\nuser = "greetd"\n',
    )
    dropin_dir = tmp_path / "etc" / "systemd" / "system" / "greetd.service.d"
    dropin_dir.mkdir(parents=True)
    (dropin_dir / "override.conf").write_text(
        "[Service]\nStandardInput=tty\nRestart=no\n", encoding="utf-8"
    )

    mod = greetd.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.useTextGreeter is True
    assert mod.restart is False


def test_greetd_ignores_vendor_restart_and_shadows_run_dropin(tmp_path: Path) -> None:
    unit_dir = tmp_path / "usr" / "lib" / "systemd" / "system"
    unit_dir.mkdir(parents=True)
    (unit_dir / "greetd.service").write_text(
        "[Service]\nRestart=always\n", encoding="utf-8"
    )
    wants_dir = tmp_path / "etc" / "systemd" / "system" / "graphical.target.wants"
    wants_dir.mkdir(parents=True)
    (wants_dir / "greetd.service").symlink_to("/usr/lib/systemd/system/greetd.service")
    _write_greetd_file(tmp_path, "config.toml", TUIGREET_AUTOLOGIN_CONFIG)

    mod = greetd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.restart is None

    run_dropin = tmp_path / "run" / "systemd" / "system" / "greetd.service.d"
    run_dropin.mkdir(parents=True)
    (run_dropin / "10-restart.conf").write_text(
        "[Service]\nRestart=always\n", encoding="utf-8"
    )
    with_run = greetd.scan(SystemContext(tmp_path))
    assert with_run is not None
    assert with_run.restart is True

    etc_dropin = tmp_path / "etc" / "systemd" / "system" / "greetd.service.d"
    etc_dropin.mkdir(parents=True)
    (etc_dropin / "10-restart.conf").symlink_to("/dev/null")
    masked = greetd.scan(SystemContext(tmp_path))
    assert masked is not None
    assert masked.restart is None


def test_greetd_and_regreet_cage_setup(tmp_path: Path) -> None:
    _enable_greetd_service(tmp_path)
    _write_greetd_file(tmp_path, "config.toml", CAGE_REGREET_CONFIG)
    _write_greetd_file(tmp_path, "regreet.toml", REGREET_TOML)
    _write_greetd_file(tmp_path, "regreet.css", REGREET_CSS)

    ctx = SystemContext(tmp_path)
    greetd_mod = greetd.scan(ctx)
    regreet_mod = regreet.scan(ctx)

    assert greetd_mod is not None
    assert greetd_mod.enable is True
    assert greetd_mod.settings == {}
    assert greetd_mod.resolve_claims() == {"greetd"}

    assert regreet_mod is not None
    assert regreet_mod.enable is True
    assert regreet_mod.cageArgs == ["-s", "-d", "-m", "last"]
    assert regreet_mod.theme_name == "Adwaita-dark"
    assert regreet_mod.iconTheme_name == "Papirus-Dark"
    assert regreet_mod.cursorTheme_name == "Bibata-Modern-Classic"
    assert regreet_mod.font is not None
    assert regreet_mod.font.name == "Inter Regular"
    assert regreet_mod.font.size == 14
    assert regreet_mod.extraCss == REGREET_CSS
    assert regreet_mod.settings == {
        "background": {
            "path": "/usr/share/backgrounds/login.jpg",
            "fit": "Cover",
        },
        "GTK": {
            "application_prefer_dark_theme": True,
        },
        "commands": {
            "reboot": ["systemctl", "reboot"],
            "poweroff": ["systemctl", "poweroff"],
        },
    }
    assert regreet_mod.resolve_claims() == {"regreet"}


def test_regreet_with_sway_compositor_keeps_greetd_command(tmp_path: Path) -> None:
    _enable_greetd_service(tmp_path)
    _write_greetd_file(
        tmp_path,
        "config.toml",
        '[default_session]\ncommand = "sway --config /etc/greetd/sway-config"\nuser = "greeter"\n',
    )
    _write_greetd_file(
        tmp_path,
        "regreet.toml",
        '[commands]\nreboot = ["systemctl", "reboot"]\n',
    )

    ctx = SystemContext(tmp_path)
    greetd_mod = greetd.scan(ctx)
    regreet_mod = regreet.scan(ctx)

    assert greetd_mod is not None
    assert greetd_mod.settings == {
        "default_session": {"command": "sway --config /etc/greetd/sway-config"}
    }
    assert regreet_mod is not None
    assert regreet_mod.enable is True
    assert regreet_mod.cageArgs == []
    assert regreet_mod.settings == {"commands": {"reboot": ["systemctl", "reboot"]}}


def test_greetd_malformed_config_still_enables(tmp_path: Path) -> None:
    _enable_greetd_service(tmp_path)
    _write_greetd_file(tmp_path, "config.toml", "[broken\ncommand = ")

    mod = greetd.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.settings == {}


@pytest.mark.nix_eval
def test_greetd_tuigreet_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _enable_greetd_service(tmp_path)
    _write_greetd_file(tmp_path, "config.toml", TUIGREET_AUTOLOGIN_CONFIG)

    mod = greetd.scan(SystemContext(tmp_path))
    assert mod is not None
    result = assert_nix_evaluates(mod)
    assert result.ok, result.stderr


@pytest.mark.nix_eval
def test_greetd_and_regreet_evaluate_together_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _enable_greetd_service(tmp_path)
    _write_greetd_file(tmp_path, "config.toml", CAGE_REGREET_CONFIG)
    _write_greetd_file(tmp_path, "regreet.toml", REGREET_TOML)
    _write_greetd_file(tmp_path, "regreet.css", REGREET_CSS)

    ctx = SystemContext(tmp_path)
    greetd_mod = greetd.scan(ctx)
    regreet_mod = regreet.scan(ctx)
    assert greetd_mod is not None
    assert regreet_mod is not None

    combined = SystemConfiguration()
    combined.merge(
        emit_config(greetd_mod, source="services.greetd", prefix=greetd_mod.prefix)
    )
    combined.merge(
        emit_config(
            regreet_mod,
            source="services.displayManager.regreet",
            prefix=regreet_mod.prefix,
        )
    )

    result = assert_nix_evaluates(combined)
    assert result.ok, result.stderr
