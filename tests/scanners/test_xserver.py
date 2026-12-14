from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.scanners.services.xserver.xserver import xserver
from nix_scribe.tools.eval import NixEvalResult

KEYBOARD_CONF = """\
# Written by systemd-localed(8)
Section "InputClass"
        Identifier "system-keyboard"
        MatchIsKeyboard "on"
        Option "XkbLayout" "de"
        Option "XkbModel" "pc105"
        Option "XkbVariant" "nodeadkeys"
        Option "XkbOptions" "grp:alt_shift_toggle"
EndSection
"""

DEBIAN_KEYBOARD = """\
XKBMODEL="pc105"
XKBLAYOUT="fr"
XKBVARIANT="oss"
XKBOPTIONS="caps:escape"
BACKSPACE="guess"
"""

VCONSOLE_CONF = """\
KEYMAP=de-latin1
XKBLAYOUT=de
XKBMODEL=pc105
XKBVARIANT=nodeadkeys
XKBOPTIONS=ctrl:nocaps
"""

TOUCHPAD_CONF = """\
Section "InputClass"
    Identifier "libinput touchpad catchall"
    MatchIsTouchpad "on"
    Driver "libinput"
    Option "Tapping" "on"
    Option "NaturalScrolling" "true"
EndSection
"""

DEVICE_CONF = """\
Section "Device"
    Identifier "AMD"
    Driver "amdgpu"
    BusID "PCI:1:0:0"
    Option "TearFree" "true"
    Option "VariableRefresh" "true"
EndSection
"""

MONITOR_CONF = """\
Section "Monitor"
    Identifier "DP-1"
    Option "DPI" "144 x 144"
    Option "DPMS" "false"
EndSection
"""

SERVER_FLAGS_CONF = """\
Section "ServerFlags"
    Option "AllowMouseOpenFail" "on"
    Option "DontZap" "false"
    Option "BlankTime" "0"
    Option "StandbyTime" "0"
EndSection
"""

SCREEN_CONF = """\
Section "Screen"
    Identifier "Screen0"
    DefaultDepth 24
EndSection
"""


def _touch(root: Path, rel_path: str, content: str = "") -> Path:
    target = root / rel_path.lstrip("/")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return target


def test_xserver_scanner_empty(tmp_path: Path) -> None:
    assert xserver.scan(SystemContext(tmp_path)) is None


def test_xserver_scanner_wayland_only_without_custom_xkb_returns_none(
    tmp_path: Path,
) -> None:
    _touch(tmp_path, "/usr/bin/Xwayland")
    _touch(tmp_path, "/etc/vconsole.conf", "KEYMAP=us\nXKBLAYOUT=us\nXKBMODEL=pc104\n")
    assert xserver.scan(SystemContext(tmp_path)) is None


def test_xserver_scanner_wayland_only_with_xkb_does_not_enable_xserver(
    tmp_path: Path,
) -> None:
    _touch(tmp_path, "/usr/bin/Xwayland")
    _touch(tmp_path, "/etc/vconsole.conf", VCONSOLE_CONF)

    mod = xserver.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is None
    assert mod.xkb is not None
    assert mod.xkb.layout == "de"
    assert mod.xkb.model == "pc105"
    assert mod.xkb.variant == "nodeadkeys"
    assert mod.xkb.options == "ctrl:nocaps"
    assert mod.resolve_claims() == set()

    cfg = emit_config(mod, source="services.xserver", prefix=mod.prefix)
    assert cfg.get(("services", "xserver", "enable")) is None
    assert cfg.get(("services", "xserver", "xkb", "layout")).value == "de"
    assert cfg.get(("services", "xserver", "xkb", "model")).value == "pc105"
    assert cfg.get(("services", "xserver", "xkb", "variant")).value == "nodeadkeys"
    assert cfg.get(("services", "xserver", "xkb", "options")).value == "ctrl:nocaps"


@pytest.mark.parametrize(
    "binary_path",
    [
        "/usr/bin/Xorg",
        "/usr/lib/xorg/Xorg",
        "/usr/libexec/Xorg",
        "/usr/lib/Xorg",
    ],
)
def test_xserver_scanner_detects_distro_xorg_binaries(
    tmp_path: Path, binary_path: str
) -> None:
    _touch(tmp_path, binary_path)

    mod = xserver.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.xkb is None
    assert mod.resolve_claims() == {"xorg-server"}


def test_xserver_scanner_xkb_precedence_and_defaults(tmp_path: Path) -> None:
    _touch(tmp_path, "/usr/bin/Xorg")
    _touch(tmp_path, "/etc/vconsole.conf", VCONSOLE_CONF)
    _touch(tmp_path, "/etc/default/keyboard", DEBIAN_KEYBOARD)
    _touch(
        tmp_path,
        "/etc/X11/xorg.conf.d/00-keyboard.conf",
        """\
Section "InputClass"
    Identifier "system-keyboard"
    MatchIsKeyboard "on"
    Option "XkbLayout" "gb"
    Option "XkbOptions" "terminate:ctrl_alt_bksp"
EndSection
""",
    )
    _touch(
        tmp_path,
        "/etc/X11/xorg.conf.d/00-keyboard.conf.bak",
        """\
Section "InputClass"
    Identifier "ignored-backup"
    MatchIsKeyboard "on"
    Option "XkbLayout" "jp"
EndSection
""",
    )

    mod = xserver.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.xkb is not None
    assert mod.xkb.layout == "gb"
    assert mod.xkb.variant == "oss"
    assert mod.xkb.model == "pc105"
    assert mod.xkb.options is None
    assert mod.inputClassSections == []


def test_xserver_scanner_full_xorg_and_xserverrc(tmp_path: Path) -> None:
    _touch(tmp_path, "/usr/bin/Xorg")
    _touch(tmp_path, "/etc/X11/xorg.conf.d/00-keyboard.conf", KEYBOARD_CONF)
    _touch(tmp_path, "/etc/X11/xorg.conf.d/10-monitor.conf", MONITOR_CONF)
    _touch(tmp_path, "/etc/X11/xorg.conf.d/10-serverflags.conf", SERVER_FLAGS_CONF)
    _touch(tmp_path, "/etc/X11/xorg.conf.d/20-amdgpu.conf", DEVICE_CONF)
    _touch(tmp_path, "/etc/X11/xorg.conf.d/30-touchpad.conf", TOUCHPAD_CONF)
    _touch(tmp_path, "/etc/X11/xorg.conf.d/40-screen.conf", SCREEN_CONF)
    _touch(
        tmp_path,
        "/etc/X11/xinit/xserverrc",
        '#!/bin/sh\nexec /usr/bin/X -ardelay 250 -arinterval 25 -listen tcp "$@"\n',
    )

    mod = xserver.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.xkb is not None
    assert mod.xkb.layout == "de"
    assert mod.xkb.model == "pc105"
    assert mod.xkb.variant == "nodeadkeys"
    assert mod.xkb.options == "grp:alt_shift_toggle"
    assert mod.dpi == 144
    assert mod.autoRepeatDelay == 250
    assert mod.autoRepeatInterval == 25
    assert mod.enableTCP is True
    assert mod.enableCtrlAltBackspace is True
    assert mod.enableTearFree is True
    assert mod.defaultDepth == 24
    assert mod.deviceSection == 'Option "VariableRefresh" "true"'
    assert mod.monitorSection == 'Option "DPMS" "false"'
    assert mod.serverFlagsSection == 'Option "BlankTime" "0"\nOption "StandbyTime" "0"'
    assert len(mod.inputClassSections) == 1
    assert 'MatchIsTouchpad "on"' in mod.inputClassSections[0]
    assert 'Option "Tapping" "on"' in mod.inputClassSections[0]
    assert mod.resolve_claims() == {"xorg-server"}

    cfg = emit_config(mod, source="services.xserver", prefix=mod.prefix)
    assert cfg.get(("services", "xserver", "enable")).value is True
    assert cfg.get(("services", "xserver", "dpi")).value == 144
    assert cfg.get(("services", "xserver", "autoRepeatDelay")).value == 250
    assert cfg.get(("services", "xserver", "autoRepeatInterval")).value == 25
    assert cfg.get(("services", "xserver", "enableTCP")).value is True
    assert cfg.get(("services", "xserver", "enableCtrlAltBackspace")).value is True
    assert cfg.get(("services", "xserver", "enableTearFree")).value is True
    assert cfg.get(("services", "xserver", "defaultDepth")).value == 24


def test_xserver_scanner_default_xserverrc_does_not_enable_tcp(tmp_path: Path) -> None:
    _touch(tmp_path, "/usr/bin/Xorg")
    _touch(
        tmp_path,
        "/etc/X11/xinit/xserverrc",
        '#!/bin/sh\nexec /usr/bin/X -nolisten tcp "$@"\n',
    )

    mod = xserver.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.enableTCP is None


def test_xserver_scanner_per_device_keyboard_goes_to_input_class_sections(
    tmp_path: Path,
) -> None:
    _touch(tmp_path, "/usr/bin/Xorg")
    _touch(
        tmp_path,
        "/etc/X11/xorg.conf.d/50-custom-usb-kbd.conf",
        """\
Section "InputClass"
    Identifier "USB Ergodox"
    MatchIsKeyboard "on"
    MatchProduct "ErgoDox EZ"
    Option "XkbLayout" "us"
    Option "XkbVariant" "colemak"
EndSection
""",
    )

    mod = xserver.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.xkb is None
    assert len(mod.inputClassSections) == 1
    assert 'MatchProduct "ErgoDox EZ"' in mod.inputClassSections[0]


def test_xserver_scanner_skips_ambiguous_multi_device_and_non_square_dpi(
    tmp_path: Path,
) -> None:
    _touch(tmp_path, "/usr/bin/Xorg")
    _touch(
        tmp_path,
        "/etc/X11/xorg.conf",
        """\
Section "Device"
    Identifier "GPU0"
    Driver "intel"
    Option "DRI" "3"
EndSection

Section "Device"
    Identifier "GPU1"
    Driver "amdgpu"
    Option "VariableRefresh" "true"
EndSection

Section "Monitor"
    Identifier "Monitor0"
    Option "DPI" "96 x 120"
EndSection
""",
    )

    mod = xserver.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.deviceSection is None
    assert mod.dpi is None
    assert mod.monitorSection == 'Option "DPI" "96 x 120"'


@pytest.mark.nix_eval
def test_xserver_full_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _touch(tmp_path, "/usr/bin/Xorg")
    _touch(tmp_path, "/etc/X11/xorg.conf.d/00-keyboard.conf", KEYBOARD_CONF)
    _touch(tmp_path, "/etc/X11/xorg.conf.d/10-monitor.conf", MONITOR_CONF)
    _touch(tmp_path, "/etc/X11/xorg.conf.d/10-serverflags.conf", SERVER_FLAGS_CONF)
    _touch(tmp_path, "/etc/X11/xorg.conf.d/20-amdgpu.conf", DEVICE_CONF)
    _touch(tmp_path, "/etc/X11/xorg.conf.d/30-touchpad.conf", TOUCHPAD_CONF)
    _touch(tmp_path, "/etc/X11/xorg.conf.d/40-screen.conf", SCREEN_CONF)
    _touch(
        tmp_path,
        "/etc/X11/xinit/xserverrc",
        '#!/bin/sh\nexec /usr/bin/X -ardelay 250 -arinterval 25 -listen tcp "$@"\n',
    )

    mod = xserver.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok


@pytest.mark.nix_eval
def test_xserver_xkb_only_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _touch(tmp_path, "/usr/bin/Xwayland")
    _touch(tmp_path, "/etc/vconsole.conf", VCONSOLE_CONF)

    mod = xserver.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is None
    assert assert_nix_evaluates(mod).ok
