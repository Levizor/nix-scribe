from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.services.libinput import libinput
from nix_scribe.tools.eval import NixEvalResult

VENDOR_STUB_CONF = """\
Section "InputClass"
        Identifier "libinput pointer catchall"
        MatchIsPointer "on"
        MatchDevicePath "/dev/input/event*"
        Driver "libinput"
EndSection

Section "InputClass"
        Identifier "libinput keyboard catchall"
        MatchIsKeyboard "on"
        MatchDevicePath "/dev/input/event*"
        Driver "libinput"
EndSection

Section "InputClass"
        Identifier "libinput touchpad catchall"
        MatchIsTouchpad "on"
        MatchDevicePath "/dev/input/event*"
        Driver "libinput"
EndSection
"""

TOUCHPAD_CONF = """\
Section "InputClass"
    Identifier "touchpad"
    Driver "libinput"
    MatchIsTouchpad "on"
    MatchDevicePath "/dev/input/event*"
    Option "Tapping" "on"
    Option "TappingButtonMap" "lmr"
    Option "TappingDragLock" "off"
    Option "NaturalScrolling" "true"
    Option "DisableWhileTyping" "true"
    Option "ClickMethod" "clickfinger"
    Option "ScrollMethod" "twofinger"
    Option "HorizontalScrolling" "false"
    Option "SendEventsMode" "disabled-on-external-mouse"
    Option "AccelSpeed" "0.3"
EndSection
"""

MOUSE_CONF = """\
Section "InputClass"
    Identifier "mouse"
    Driver "libinput"
    MatchIsPointer "on"
    MatchIsTouchpad "off"
    MatchDevicePath "/dev/input/event4"
    Option "AccelProfile" "flat"
    Option "AccelSpeed" "-0.5"
    Option "LeftHanded" "true"
    Option "MiddleEmulation" "false"
    Option "ScrollMethod" "button"
    Option "ScrollButton" "2"
    Option "ButtonMapping" "1 2 3 4 5 0 7"
    Option "CalibrationMatrix" "1 0 0 0 1 0 0 0 1"
    Option "TransformationMatrix" "0.5 0 0 0 0.8 0.1 0 0 1"
EndSection
"""

CUSTOM_ACCEL_CONF = """\
Section "InputClass"
    Identifier "custom-accel-mouse"
    MatchDriver "libinput"
    MatchIsPointer "on"
    Option "AccelProfile" "custom"
    Option "AccelPointsFallback" "0.0 1.0 2.4 2.5"
    Option "AccelPointsMotion" "0.0 1.5 3.0"
    Option "AccelPointsScroll" "0.0 0.5 1.0"
    Option "AccelStepFallback" "0.1"
    Option "AccelStepMotion" "0.2"
    Option "AccelStepScroll" "0.05"
EndSection
"""


def _touch(root: Path, rel_path: str, content: str = "") -> Path:
    target = root / rel_path.lstrip("/")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return target


def test_libinput_scanner_discovered_by_loader() -> None:
    scanners = ScannerLoader().discover()
    assert "services.libinput" in scanners


def test_libinput_scanner_empty(tmp_path: Path) -> None:
    assert libinput.scan(SystemContext(tmp_path)) is None


def test_libinput_scanner_skips_vendor_default_stubs(tmp_path: Path) -> None:
    _touch(tmp_path, "/etc/X11/xorg.conf.d/40-libinput.conf", VENDOR_STUB_CONF)
    assert libinput.scan(SystemContext(tmp_path)) is None


def test_libinput_scanner_ignores_non_libinput_and_device_scoped_sections(
    tmp_path: Path,
) -> None:
    _touch(
        tmp_path,
        "/etc/X11/xorg.conf.d/50-synaptics.conf",
        """\
Section "InputClass"
    Identifier "synaptics touchpad"
    Driver "synaptics"
    MatchIsTouchpad "on"
    Option "TapButton1" "1"
    Option "NaturalScrolling" "true"
EndSection
""",
    )
    _touch(
        tmp_path,
        "/etc/X11/xorg.conf.d/60-specific-mouse.conf",
        """\
Section "InputClass"
    Identifier "Logitech MX Master"
    Driver "libinput"
    MatchIsPointer "on"
    MatchProduct "MX Master 3"
    Option "AccelProfile" "flat"
EndSection
""",
    )
    assert libinput.scan(SystemContext(tmp_path)) is None


def test_libinput_scanner_touchpad_and_mouse(tmp_path: Path) -> None:
    _touch(tmp_path, "/etc/X11/xorg.conf.d/30-touchpad.conf", TOUCHPAD_CONF)
    _touch(tmp_path, "/etc/X11/xorg.conf.d/40-mouse.conf", MOUSE_CONF)

    mod = libinput.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.resolve_claims() == {"xf86-input-libinput"}

    assert mod.touchpad is not None
    assert mod.touchpad.dev is None
    assert mod.touchpad.tapping is True
    assert mod.touchpad.tappingButtonMap == "lmr"
    assert mod.touchpad.tappingDragLock is False
    assert mod.touchpad.naturalScrolling is True
    assert mod.touchpad.disableWhileTyping is True
    assert mod.touchpad.clickMethod == "clickfinger"
    assert mod.touchpad.scrollMethod == "twofinger"
    assert mod.touchpad.horizontalScrolling is False
    assert mod.touchpad.sendEventsMode == "disabled-on-external-mouse"
    assert mod.touchpad.accelSpeed == "0.3"

    assert mod.mouse is not None
    assert mod.mouse.dev == "/dev/input/event4"
    assert mod.mouse.accelProfile == "flat"
    assert mod.mouse.accelSpeed == "-0.5"
    assert mod.mouse.leftHanded is True
    assert mod.mouse.middleEmulation is False
    assert mod.mouse.scrollMethod == "button"
    assert mod.mouse.scrollButton == 2
    assert mod.mouse.buttonMapping == "1 2 3 4 5 0 7"
    assert mod.mouse.calibrationMatrix == "1 0 0 0 1 0 0 0 1"
    assert mod.mouse.transformationMatrix == "0.5 0 0 0 0.8 0.1 0 0 1"

    cfg = emit_config(mod, source="services.libinput", prefix=mod.prefix)
    assert cfg.get(("services", "libinput", "enable")).value is True
    assert (
        cfg.get(("services", "libinput", "touchpad", "naturalScrolling")).value is True
    )
    assert cfg.get(("services", "libinput", "mouse", "accelProfile")).value == "flat"
    assert cfg.get(("services", "libinput", "mouse", "scrollButton")).value == 2


def test_libinput_scanner_custom_accel_and_negated_bools(tmp_path: Path) -> None:
    _touch(tmp_path, "/etc/X11/xorg.conf.d/50-custom-accel.conf", CUSTOM_ACCEL_CONF)
    _touch(
        tmp_path,
        "/etc/X11/xorg.conf.d/60-negated.conf",
        """\
Section "InputClass"
    Identifier "touchpad-negated"
    Driver "libinput"
    MatchIsTouchpad "on"
    Option "NoTapping"
    Option "ClickMethod" "invalid-enum"
    Option "ScrollButton" "not-an-int"
EndSection
""",
    )

    mod = libinput.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.mouse is not None
    assert mod.mouse.accelProfile == "custom"
    assert mod.mouse.accelPointsFallback == [0.0, 1.0, 2.4, 2.5]
    assert mod.mouse.accelPointsMotion == [0.0, 1.5, 3.0]
    assert mod.mouse.accelPointsScroll == [0.0, 0.5, 1.0]
    assert mod.mouse.accelStepFallback == 0.1
    assert mod.mouse.accelStepMotion == 0.2
    assert mod.mouse.accelStepScroll == 0.05

    assert mod.touchpad is not None
    assert mod.touchpad.tapping is False
    assert mod.touchpad.clickMethod is None
    assert mod.touchpad.scrollButton is None


def test_libinput_scanner_later_conf_overrides_earlier(tmp_path: Path) -> None:
    _touch(
        tmp_path,
        "/etc/X11/xorg.conf.d/10-touchpad.conf",
        """\
Section "InputClass"
    Identifier "touchpad"
    Driver "libinput"
    MatchIsTouchpad "on"
    Option "NaturalScrolling" "true"
    Option "Tapping" "on"
EndSection
""",
    )
    _touch(
        tmp_path,
        "/etc/X11/xorg.conf.d/90-override.conf",
        """\
Section "InputClass"
    Identifier "touchpad-override"
    Driver "libinput"
    MatchIsTouchpad "on"
    Option "NaturalScrolling" "false"
EndSection
""",
    )

    mod = libinput.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.mouse is None
    assert mod.touchpad is not None
    assert mod.touchpad.naturalScrolling is False
    assert mod.touchpad.tapping is True


@pytest.mark.nix_eval
def test_libinput_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _touch(tmp_path, "/etc/X11/xorg.conf.d/30-touchpad.conf", TOUCHPAD_CONF)
    _touch(tmp_path, "/etc/X11/xorg.conf.d/40-mouse.conf", MOUSE_CONF)

    mod = libinput.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok


@pytest.mark.nix_eval
def test_libinput_custom_accel_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _touch(tmp_path, "/etc/X11/xorg.conf.d/50-custom-accel.conf", CUSTOM_ACCEL_CONF)

    mod = libinput.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
