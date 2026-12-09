from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.console.console import console
from nix_scribe.tools.eval import NixEvalResult

VCONSOLE_CONF = """\
# /etc/vconsole.conf
KEYMAP=de-latin1
FONT=eurlatgr.psfu
"""

DEBIAN_KEYBOARD = """\
# KEYBOARD CONFIGURATION FILE
XKBMODEL="pc105"
XKBLAYOUT="de"
XKBVARIANT=""
XKBOPTIONS=""
BACKSPACE="guess"
"""

DEBIAN_CONSOLE_SETUP_DEFAULT = """\
ACTIVE_CONSOLES="/dev/tty[1-6]"
CHARMAP="UTF-8"
CODESET="guess"
FONTFACE="Fixed"
FONTSIZE="8x16"
"""

DEBIAN_CONSOLE_SETUP_EXPLICIT_FONT = """\
ACTIVE_CONSOLES="/dev/tty[1-6]"
CHARMAP="UTF-8"
FONT="LatArCyrHeb-16.psf.gz"
"""

MKINITCPIO_SD_VCONSOLE = """\
HOOKS=(base systemd autodetect kms keyboard sd-vconsole block filesystems fsck)
"""


def test_console_scanner_is_discovered() -> None:
    scanners = ScannerLoader().discover()
    assert "console" in scanners


def test_console_scanner_empty(tmp_path: Path) -> None:
    assert console.scan(SystemContext(tmp_path)) is None


def test_console_scanner_vconsole_conf(tmp_path: Path) -> None:
    etc = tmp_path / "etc"
    etc.mkdir(parents=True)
    (etc / "vconsole.conf").write_text(VCONSOLE_CONF, encoding="utf-8")

    mod = console.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.keyMap == "de-latin1"
    assert mod.font == "eurlatgr"
    assert mod.earlySetup is None
    assert mod.resolve_claims() == {"kbd"}

    cfg = emit_config(mod, source="console", prefix=mod.prefix)
    assert cfg.get(("console", "keyMap")).value == "de-latin1"
    assert cfg.get(("console", "font")).value == "eurlatgr"
    assert cfg.get(("console", "earlySetup")) is None


def test_console_scanner_ignores_kernel_keymap(tmp_path: Path) -> None:
    etc = tmp_path / "etc"
    etc.mkdir(parents=True)
    (etc / "vconsole.conf").write_text("KEYMAP=@kernel\n", encoding="utf-8")

    assert console.scan(SystemContext(tmp_path)) is None


def test_console_scanner_debian_keyboard_and_console_setup(tmp_path: Path) -> None:
    default_dir = tmp_path / "etc" / "default"
    default_dir.mkdir(parents=True)
    (default_dir / "keyboard").write_text(DEBIAN_KEYBOARD, encoding="utf-8")
    (default_dir / "console-setup").write_text(
        DEBIAN_CONSOLE_SETUP_EXPLICIT_FONT, encoding="utf-8"
    )

    mod = console.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.keyMap == "de"
    assert mod.font == "LatArCyrHeb-16"
    assert mod.earlySetup is None


@pytest.mark.parametrize(
    ("xkb_layout", "xkb_variant", "expected"),
    [
        ("gb,us", "", "uk"),
        ("se", "", "sv-latin1"),
        ("jp", "", "jp106"),
        ("ch", "", "sg-latin1"),
        ("ch", "fr", "fr_CH"),
        ("latam", "", "la-latin1"),
        ("be", "", "be-latin1"),
        ("br", "", "br-abnt2"),
        ("pt", "", "pt-latin1"),
        ("rs", "latin", "sr-latin"),
        ("sk", "qwerty", "sk-qwerty"),
        ("us", "dvorak", "dvorak"),
    ],
)
def test_console_scanner_debian_keyboard_xkb_mappings(
    tmp_path: Path,
    xkb_layout: str,
    xkb_variant: str,
    expected: str,
) -> None:
    default_dir = tmp_path / "etc" / "default"
    default_dir.mkdir(parents=True)
    (default_dir / "keyboard").write_text(
        f'XKBLAYOUT="{xkb_layout}"\nXKBVARIANT="{xkb_variant}"\n',
        encoding="utf-8",
    )

    mod = console.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.keyMap == expected


def test_console_scanner_vconsole_overrides_debian_files(tmp_path: Path) -> None:
    default_dir = tmp_path / "etc" / "default"
    default_dir.mkdir(parents=True)
    (default_dir / "keyboard").write_text(DEBIAN_KEYBOARD, encoding="utf-8")
    (default_dir / "console-setup").write_text(
        DEBIAN_CONSOLE_SETUP_EXPLICIT_FONT, encoding="utf-8"
    )
    (tmp_path / "etc" / "vconsole.conf").write_text(
        "KEYMAP=fr\nFONT=ter-v16n\n", encoding="utf-8"
    )

    mod = console.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.keyMap == "fr"
    assert mod.font == "ter-v16n"


def test_console_scanner_stock_console_setup_without_font_returns_none(
    tmp_path: Path,
) -> None:
    default_dir = tmp_path / "etc" / "default"
    default_dir.mkdir(parents=True)
    (default_dir / "console-setup").write_text(
        DEBIAN_CONSOLE_SETUP_DEFAULT, encoding="utf-8"
    )

    assert console.scan(SystemContext(tmp_path)) is None


def test_console_scanner_early_setup_mkinitcpio_hooks(tmp_path: Path) -> None:
    etc = tmp_path / "etc"
    etc.mkdir(parents=True)
    (etc / "vconsole.conf").write_text(VCONSOLE_CONF, encoding="utf-8")
    (etc / "mkinitcpio.conf").write_text(MKINITCPIO_SD_VCONSOLE, encoding="utf-8")

    mod = console.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.keyMap == "de-latin1"
    assert mod.font == "eurlatgr"
    assert mod.earlySetup is True


def test_console_scanner_early_setup_mkinitcpio_dropin_append(tmp_path: Path) -> None:
    etc = tmp_path / "etc"
    dropin_dir = etc / "mkinitcpio.conf.d"
    dropin_dir.mkdir(parents=True)
    (etc / "vconsole.conf").write_text("KEYMAP=de-latin1\n", encoding="utf-8")
    (etc / "mkinitcpio.conf").write_text(
        "HOOKS=(base udev autodetect keyboard keymap block filesystems)\n",
        encoding="utf-8",
    )
    (dropin_dir / "10-resume.conf").write_text("HOOKS+=(resume)\n", encoding="utf-8")

    mod = console.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.keyMap == "de-latin1"
    assert mod.earlySetup is True


def test_console_scanner_early_setup_initramfs_tools(tmp_path: Path) -> None:
    default_dir = tmp_path / "etc" / "default"
    initramfs_dir = tmp_path / "etc" / "initramfs-tools"
    default_dir.mkdir(parents=True)
    initramfs_dir.mkdir(parents=True)
    (default_dir / "keyboard").write_text(DEBIAN_KEYBOARD, encoding="utf-8")
    (initramfs_dir / "initramfs.conf").write_text(
        "MODULES=most\nKEYMAP=y\n", encoding="utf-8"
    )

    mod = console.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.keyMap == "de"
    assert mod.earlySetup is True


def test_console_scanner_early_setup_ignored_without_console_config(
    tmp_path: Path,
) -> None:
    etc = tmp_path / "etc"
    etc.mkdir(parents=True)
    (etc / "mkinitcpio.conf").write_text(MKINITCPIO_SD_VCONSOLE, encoding="utf-8")

    assert console.scan(SystemContext(tmp_path)) is None


@pytest.mark.nix_eval
def test_console_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    etc = tmp_path / "etc"
    etc.mkdir(parents=True)
    (etc / "vconsole.conf").write_text(VCONSOLE_CONF, encoding="utf-8")
    (etc / "mkinitcpio.conf").write_text(MKINITCPIO_SD_VCONSOLE, encoding="utf-8")

    mod = console.scan(SystemContext(tmp_path))
    assert mod is not None
    result = assert_nix_evaluates(mod)
    assert result.ok, result.error
