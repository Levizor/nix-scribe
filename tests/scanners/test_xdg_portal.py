from collections.abc import Callable
from pathlib import Path

import pytest
from nix_scribe_tools.eval import NixEvalResult

from nix_scribe.export.expr import nix_raw, nix_with_expr
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.scanners.xdg.portal import portal

COMMON_PORTALS_CONF = """\
# System-wide portal preferences
[preferred]
default=gtk
org.freedesktop.impl.portal.Secret=gnome-keyring;kwallet
"""

SWAY_PORTALS_CONF = """\
[preferred]
default=wlr;gtk;
org.freedesktop.impl.portal.Screenshot=wlr
org.freedesktop.impl.portal.ScreenCast=wlr
org.freedesktop.impl.portal.Secret=none
"""

WLR_CONFIG = """\
[screencast]
output_name=HDMI-A-1
max_fps=30
chooser_type=simple
chooser_cmd=slurp -f %o -or
"""


def _write_portal_file(
    tmp_path: Path, name: str, base: str = "usr/share/xdg-desktop-portal/portals"
) -> None:
    portals_dir = tmp_path / base
    portals_dir.mkdir(parents=True, exist_ok=True)
    (portals_dir / f"{name}.portal").write_text(
        f"[portal]\nDBusName=org.freedesktop.impl.portal.desktop.{name}\n",
        encoding="utf-8",
    )


def test_xdg_portal_scanner_empty(tmp_path: Path) -> None:
    assert portal.scan(SystemContext(tmp_path)) is None


def test_xdg_portal_scanner_config_without_backends_returns_none(
    tmp_path: Path,
) -> None:
    conf_dir = tmp_path / "etc" / "xdg" / "xdg-desktop-portal"
    conf_dir.mkdir(parents=True)
    (conf_dir / "portals.conf").write_text(COMMON_PORTALS_CONF, encoding="utf-8")

    assert portal.scan(SystemContext(tmp_path)) is None


def test_xdg_portal_scanner_backends_and_claims(tmp_path: Path) -> None:
    _write_portal_file(tmp_path, "gtk")
    _write_portal_file(tmp_path, "kde")
    _write_portal_file(
        tmp_path, "hyprland", base="usr/local/share/xdg-desktop-portal/portals"
    )
    _write_portal_file(tmp_path, "unknown-custom")

    portals_dir = tmp_path / "usr" / "share" / "xdg-desktop-portal" / "portals"
    (portals_dir / "README.txt").write_text("ignore me", encoding="utf-8")
    (portals_dir / "dir.portal").mkdir()

    mod = portal.scan(SystemContext(tmp_path))

    expected = [
        "kdePackages.xdg-desktop-portal-kde",
        "xdg-desktop-portal-gtk",
        "xdg-desktop-portal-hyprland",
    ]

    assert mod is not None
    assert mod.enable is True
    assert mod.wlr_enable is None
    assert mod.extraPortals == nix_with_expr(
        "pkgs", [nix_raw(attr) for attr in expected]
    )
    assert mod.resolve_claims() == {
        "xdg-desktop-portal",
        "xdg-utils",
        "kdePackages.xdg-desktop-portal-kde",
        "xdg-desktop-portal-gtk",
        "xdg-desktop-portal-hyprland",
    }

    cfg = emit_config(mod, source="xdg.portal", prefix=mod.prefix)
    assert cfg.get(("xdg", "portal", "enable")).value is True
    assert cfg.get(("xdg", "portal", "extraPortals")).value == nix_with_expr(
        "pkgs", [nix_raw(attr) for attr in expected]
    )


def test_xdg_portal_scanner_portals_conf(tmp_path: Path) -> None:
    _write_portal_file(tmp_path, "gtk")
    _write_portal_file(tmp_path, "wlr")

    conf_dir = tmp_path / "etc" / "xdg" / "xdg-desktop-portal"
    conf_dir.mkdir(parents=True)
    (conf_dir / "portals.conf").write_text(COMMON_PORTALS_CONF, encoding="utf-8")
    (conf_dir / "sway-portals.conf").write_text(SWAY_PORTALS_CONF, encoding="utf-8")
    (conf_dir / "x-cinnamon-portals.conf").write_text(
        "[preferred]\ndefault=*\n", encoding="utf-8"
    )
    (conf_dir / "empty-portals.conf").write_text(
        "[preferred]\n# nothing active\n", encoding="utf-8"
    )
    (conf_dir / "malformed-portals.conf").write_text("default=gtk\n", encoding="utf-8")
    (conf_dir / "-portals.conf").write_text(
        "[preferred]\ndefault=gtk\n", encoding="utf-8"
    )
    (conf_dir / "portals.conf.bak").write_text(
        "[preferred]\ndefault=kde\n", encoding="utf-8"
    )

    mod = portal.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.wlr_enable is True
    assert mod.extraPortals == nix_with_expr(
        "pkgs", [nix_raw("xdg-desktop-portal-gtk")]
    )
    assert mod.config == {
        "common": {
            "default": ["gtk"],
            "org.freedesktop.impl.portal.Secret": ["gnome-keyring", "kwallet"],
        },
        "sway": {
            "default": ["wlr", "gtk"],
            "org.freedesktop.impl.portal.Screenshot": ["wlr"],
            "org.freedesktop.impl.portal.ScreenCast": ["wlr"],
            "org.freedesktop.impl.portal.Secret": ["none"],
        },
        "x-cinnamon": {
            "default": ["*"],
        },
    }
    assert mod.resolve_claims() == {
        "xdg-desktop-portal",
        "xdg-utils",
        "xdg-desktop-portal-gtk",
        "xdg-desktop-portal-wlr",
    }

    cfg = emit_config(mod, source="xdg.portal", prefix=mod.prefix)
    assert cfg.get(("xdg", "portal", "wlr", "enable")).value is True
    assert cfg.get(("xdg", "portal", "config", "common", "default")).value == ["gtk"]
    assert cfg.get(("xdg", "portal", "config", "sway", "default")).value == [
        "wlr",
        "gtk",
    ]


def test_xdg_portal_scanner_wlr_settings(tmp_path: Path) -> None:
    wlr_dir = tmp_path / "etc" / "xdg" / "xdg-desktop-portal-wlr"
    wlr_dir.mkdir(parents=True)
    (wlr_dir / "config").write_text(WLR_CONFIG, encoding="utf-8")

    mod = portal.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.wlr_enable is True
    assert mod.extraPortals is None
    assert mod.wlr_settings == {
        "screencast": {
            "output_name": "HDMI-A-1",
            "max_fps": 30,
            "chooser_type": "simple",
            "chooser_cmd": "slurp -f %o -or",
        }
    }
    assert mod.resolve_claims() == {
        "xdg-desktop-portal",
        "xdg-utils",
        "xdg-desktop-portal-wlr",
    }


def test_xdg_portal_scanner_malformed_wlr_config_keeps_wlr_enabled(
    tmp_path: Path,
) -> None:
    _write_portal_file(tmp_path, "wlr")
    wlr_dir = tmp_path / "etc" / "xdg" / "xdg-desktop-portal-wlr"
    wlr_dir.mkdir(parents=True)
    (wlr_dir / "config").write_text("max_fps=30\n", encoding="utf-8")

    mod = portal.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.wlr_enable is True
    assert mod.wlr_settings == {}


@pytest.mark.nix_eval
def test_xdg_portal_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _write_portal_file(tmp_path, "gtk")
    _write_portal_file(tmp_path, "kde")
    _write_portal_file(tmp_path, "wlr")

    conf_dir = tmp_path / "etc" / "xdg" / "xdg-desktop-portal"
    conf_dir.mkdir(parents=True)
    (conf_dir / "portals.conf").write_text(COMMON_PORTALS_CONF, encoding="utf-8")
    (conf_dir / "sway-portals.conf").write_text(SWAY_PORTALS_CONF, encoding="utf-8")

    wlr_dir = tmp_path / "etc" / "xdg" / "xdg-desktop-portal-wlr"
    wlr_dir.mkdir(parents=True)
    (wlr_dir / "config").write_text(WLR_CONFIG, encoding="utf-8")

    mod = portal.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok


@pytest.mark.nix_eval
def test_xdg_portal_wlr_only_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    wlr_dir = tmp_path / "etc" / "xdg" / "xdg-desktop-portal-wlr"
    wlr_dir.mkdir(parents=True)
    (wlr_dir / "config").write_text(WLR_CONFIG, encoding="utf-8")

    mod = portal.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok


def test_xdg_portal_scanner_lxqt_uses_lxqt_enable(tmp_path: Path) -> None:
    _write_portal_file(tmp_path, "lxqt")

    mod = portal.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.lxqt_enable is True
    assert mod.extraPortals is None
    assert mod.resolve_claims() == {
        "xdg-desktop-portal",
        "xdg-utils",
        "lxqt.xdg-desktop-portal-lxqt",
    }

    cfg = emit_config(mod, source="xdg.portal", prefix=mod.prefix)
    assert cfg.get(("xdg", "portal", "lxqt", "enable")).value is True


@pytest.mark.nix_eval
def test_xdg_portal_lxqt_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _write_portal_file(tmp_path, "lxqt")

    mod = portal.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
