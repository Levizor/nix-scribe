from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.export import SystemConfiguration
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.services.xserver.displayManager.lightdm import lightdm
from nix_scribe.scanners.services.xserver.xserver import xserver
from nix_scribe.tools.eval import NixEvalResult


def _enable_lightdm(root: Path, *, via_alias: bool = True) -> None:
    unit = root / "usr/lib/systemd/system/lightdm.service"
    unit.parent.mkdir(parents=True, exist_ok=True)
    unit.write_text("[Unit]\nDescription=Light Display Manager\n", encoding="utf-8")

    if via_alias:
        dm_link = root / "etc/systemd/system/display-manager.service"
        dm_link.parent.mkdir(parents=True, exist_ok=True)
        dm_link.symlink_to("/usr/lib/systemd/system/lightdm.service")
    else:
        wants = root / "etc/systemd/system/graphical.target.wants/lightdm.service"
        wants.parent.mkdir(parents=True, exist_ok=True)
        wants.symlink_to("/usr/lib/systemd/system/lightdm.service")


def _enable_xorg(root: Path) -> None:
    xorg = root / "usr/lib/xorg/Xorg"
    xorg.parent.mkdir(parents=True, exist_ok=True)
    xorg.touch()


def test_lightdm_scanner_empty_and_disabled(tmp_path: Path) -> None:
    assert lightdm.scan(SystemContext(tmp_path)) is None

    unit = tmp_path / "usr/lib/systemd/system/lightdm.service"
    unit.parent.mkdir(parents=True)
    unit.write_text("[Unit]\nDescription=Light Display Manager\n", encoding="utf-8")
    assert lightdm.scan(SystemContext(tmp_path)) is None


def test_lightdm_gtk_greeter_and_autologin_timeout(tmp_path: Path) -> None:
    _enable_lightdm(tmp_path)

    etc_lightdm = tmp_path / "etc/lightdm"
    etc_lightdm.mkdir(parents=True)
    (etc_lightdm / "lightdm.conf").write_text(
        "[Seat:*]\ngreeter-session=lightdm-gtk-greeter\nautologin-user-timeout=10\n",
        encoding="utf-8",
    )
    (etc_lightdm / "lightdm-gtk-greeter.conf").write_text(
        "[greeter]\n"
        "theme-name = Arc-Dark\n"
        "icon-theme-name = Papirus-Dark\n"
        "cursor-theme-name = Bibata-Modern-Ice\n"
        "cursor-theme-size = 24\n"
        "background = #2e3440\n"
        "clock-format = %H:%M\n"
        "indicators = ~host;~spacer;~clock;~spacer;~session;~power\n",
        encoding="utf-8",
    )

    mod = lightdm.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.autoLogin_timeout == 10
    assert mod.background == "#2e3440"
    assert mod.greeters is not None
    assert mod.greeters.gtk is not None
    assert mod.greeters.slick is None
    assert mod.greeters.mini is None
    assert mod.greeters.gtk.theme_name == "Arc-Dark"
    assert mod.greeters.gtk.iconTheme_name == "Papirus-Dark"
    assert mod.greeters.gtk.cursorTheme is not None
    assert mod.greeters.gtk.cursorTheme.name == "Bibata-Modern-Ice"
    assert mod.greeters.gtk.cursorTheme.size == 24
    assert mod.greeters.gtk.clock_format == "%H:%M"
    assert mod.greeters.gtk.indicators == [
        "~host",
        "~spacer",
        "~clock",
        "~spacer",
        "~session",
        "~power",
    ]
    assert mod.resolve_claims() == {"lightdm", "lightdm-gtk-greeter"}

    cfg = emit_config(mod, source=lightdm.name, prefix=mod.prefix)
    assert isinstance(cfg, SystemConfiguration)
    prefix = ("services", "xserver", "displayManager", "lightdm")
    assert cfg.get((*prefix, "enable")).value is True
    assert cfg.get((*prefix, "autoLogin", "timeout")).value == 10
    assert cfg.get((*prefix, "background")).value == "#2e3440"
    assert cfg.get((*prefix, "greeters", "gtk", "theme", "name")).value == "Arc-Dark"
    assert cfg.get((*prefix, "greeters", "gtk", "clock-format")).value == "%H:%M"
    assert cfg.get((*prefix, "greeters", "gtk", "indicators")).value == [
        "~host",
        "~spacer",
        "~clock",
        "~spacer",
        "~session",
        "~power",
    ]


def test_lightdm_config_precedence_and_slick_greeter(tmp_path: Path) -> None:
    _enable_lightdm(tmp_path, via_alias=False)

    vendor_d = tmp_path / "usr/share/lightdm/lightdm.conf.d"
    vendor_d.mkdir(parents=True)
    (vendor_d / "50-default.conf").write_text(
        "[SeatDefaults]\ngreeter-session=lightdm-gtk-greeter\nautologin-user-timeout=5\n",
        encoding="utf-8",
    )

    etc_d = tmp_path / "etc/lightdm/lightdm.conf.d"
    etc_d.mkdir(parents=True)
    (etc_d / "10-greeter.conf").write_text(
        "[Seat:*]\ngreeter-session=slick-greeter\n",
        encoding="utf-8",
    )
    (tmp_path / "etc/lightdm/lightdm.conf").write_text(
        "[Seat:*]\nautologin-user-timeout=15\n",
        encoding="utf-8",
    )
    (tmp_path / "etc/lightdm/slick-greeter.conf").write_text(
        "[Greeter]\n"
        "background=/usr/share/backgrounds/default.png\n"
        "background-color=#1a1b26\n"
        "theme-name=Mint-Y-Dark\n"
        "icon-theme-name=Mint-Y\n"
        "font-name=Noto Sans 11\n"
        "cursor-theme-name=DMZ-White\n"
        "cursor-theme-size=32\n"
        "draw-user-backgrounds=true\n",
        encoding="utf-8",
    )

    mod = lightdm.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.autoLogin_timeout == 15
    # Non-hex image path in background= falls through; background-color= is ignored only if background= is hex.
    assert mod.background is None
    assert mod.greeters is not None
    assert mod.greeters.gtk is None
    assert mod.greeters.slick is not None
    assert mod.greeters.slick.enable is True
    assert mod.greeters.slick.theme_name == "Mint-Y-Dark"
    assert mod.greeters.slick.iconTheme_name == "Mint-Y"
    assert mod.greeters.slick.font_name == "Noto Sans 11"
    assert mod.greeters.slick.cursorTheme is not None
    assert mod.greeters.slick.cursorTheme.name == "DMZ-White"
    assert mod.greeters.slick.cursorTheme.size == 32
    assert mod.greeters.slick.draw_user_backgrounds is True
    assert mod.resolve_claims() == {"lightdm", "lightdm-slick-greeter"}


def test_lightdm_slick_hex_background_color_and_fedora_image_skip(
    tmp_path: Path,
) -> None:
    _enable_lightdm(tmp_path)

    etc_lightdm = tmp_path / "etc/lightdm"
    etc_lightdm.mkdir(parents=True)
    (etc_lightdm / "lightdm-gtk-greeter.conf").write_text(
        "[greeter]\nbackground=/usr/share/backgrounds/default.jxl\n",
        encoding="utf-8",
    )
    mod = lightdm.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.background is None
    assert mod.greeters is None
    assert mod.resolve_claims() == {"lightdm", "lightdm-gtk-greeter"}


def test_lightdm_mini_greeter_and_unknown_greeter(tmp_path: Path) -> None:
    _enable_lightdm(tmp_path)

    etc_lightdm = tmp_path / "etc/lightdm"
    etc_lightdm.mkdir(parents=True)
    (etc_lightdm / "lightdm.conf").write_text(
        "[Seat:*]\ngreeter-session=lightdm-mini-greeter\n",
        encoding="utf-8",
    )
    (etc_lightdm / "lightdm-mini-greeter.conf").write_text(
        '[greeter]\nuser = alice\n[greeter-theme]\nbackground-color = "#1B1D1E"\n',
        encoding="utf-8",
    )

    mod = lightdm.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.background == "#1B1D1E"
    assert mod.greeters is not None
    assert mod.greeters.mini is not None
    assert mod.greeters.mini.enable is True
    assert mod.greeters.mini.user == "alice"
    assert mod.resolve_claims() == {"lightdm", "lightdm-mini-greeter"}

    (etc_lightdm / "lightdm.conf").write_text(
        "[Seat:*]\ngreeter-session=lightdm-webkit2-greeter\n",
        encoding="utf-8",
    )
    unknown = lightdm.scan(SystemContext(tmp_path))
    assert unknown is not None
    assert unknown.greeters is None
    assert unknown.resolve_claims() == {"lightdm"}


def test_lightdm_fallback_greeter_detection_by_binary(tmp_path: Path) -> None:
    _enable_lightdm(tmp_path)
    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "slick-greeter").touch()

    mod = lightdm.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.greeters is not None
    assert mod.greeters.slick is not None
    assert mod.greeters.slick.enable is True
    assert mod.resolve_claims() == {"lightdm", "lightdm-slick-greeter"}


def test_lightdm_scanner_discovered() -> None:
    assert "services.xserver.displayManager.lightdm" in ScannerLoader().discover()


@pytest.mark.nix_eval
@pytest.mark.parametrize("greeter", ["gtk", "slick", "mini"])
def test_lightdm_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
    greeter: str,
) -> None:
    _enable_xorg(tmp_path)
    _enable_lightdm(tmp_path)

    etc_lightdm = tmp_path / "etc/lightdm"
    etc_lightdm.mkdir(parents=True)

    if greeter == "gtk":
        (etc_lightdm / "lightdm.conf").write_text(
            "[Seat:*]\ngreeter-session=lightdm-gtk-greeter\nautologin-user-timeout=5\n",
            encoding="utf-8",
        )
        (etc_lightdm / "lightdm-gtk-greeter.conf").write_text(
            "[greeter]\n"
            "theme-name = Arc-Dark\n"
            "background = #2e3440\n"
            "clock-format = %H:%M\n"
            "indicators = ~host;~clock;~power\n",
            encoding="utf-8",
        )
    elif greeter == "slick":
        (etc_lightdm / "lightdm.conf").write_text(
            "[Seat:*]\ngreeter-session=slick-greeter\n",
            encoding="utf-8",
        )
        (etc_lightdm / "slick-greeter.conf").write_text(
            "[Greeter]\n"
            "background-color = #1a1b26\n"
            "theme-name = Mint-Y-Dark\n"
            "draw-user-backgrounds = true\n",
            encoding="utf-8",
        )
    else:
        (etc_lightdm / "lightdm.conf").write_text(
            "[Seat:*]\ngreeter-session=lightdm-mini-greeter\n",
            encoding="utf-8",
        )
        (etc_lightdm / "lightdm-mini-greeter.conf").write_text(
            '[greeter]\nuser = alice\n[greeter-theme]\nbackground-color = "#1B1D1E"\n',
            encoding="utf-8",
        )

    context = SystemContext(tmp_path)
    merged = SystemConfiguration()
    for scanner in (xserver, lightdm):
        mod = scanner.scan(context)
        assert mod is not None
        merged.merge(emit_config(mod, source=scanner.name, prefix=mod.prefix))

    result = assert_nix_evaluates(merged)
    assert result.ok, result.stderr
