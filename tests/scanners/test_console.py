from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.export.expr import RawExpr, WithExpr
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.lib.packages.models import (
    DiscoveredPackage,
    InstallReason,
    PackageState,
    ResolvedPackage,
)
from nix_scribe.nixscribe import NixScribe
from nix_scribe.scanners.console.console import console
from nix_scribe.scanners.environment.system_packages import system_packages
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
    assert mod.packages == WithExpr("pkgs", [RawExpr("terminus_font")])
    assert mod.resolve_claims() == {"kbd", "terminus_font"}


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


@pytest.mark.parametrize(
    ("raw_font", "expected_font", "expected_pkg"),
    [
        ("ter-132n", "ter-132n", "terminus_font"),
        ("ter-v16n.psf.gz", "ter-v16n", "terminus_font"),
        ("ter-powerline-v16n.psf.gz", "ter-powerline-v16n", "powerline-fonts"),
        ("spleen-16x32.psfu", "spleen-16x32", "spleen"),
        ("Tamzen10x20r.psf", "Tamzen10x20r", "tamzen"),
        ("Tamsyn8x16r.psf.gz", "Tamsyn8x16r", "tamsyn"),
        ("cozette.psfu", "cozette", "cozette"),
        ("unifont.psf.gz", "unifont", "unifont"),
        ("gohufont-14.psf.gz", "gohufont-14", "gohufont"),
        ("scientifica.psf", "scientifica", "scientifica"),
    ],
)
def test_console_scanner_maps_non_kbd_font_packages(
    tmp_path: Path,
    raw_font: str,
    expected_font: str,
    expected_pkg: str,
) -> None:
    etc = tmp_path / "etc"
    etc.mkdir(parents=True)
    (etc / "vconsole.conf").write_text(f"FONT={raw_font}\n", encoding="utf-8")

    mod = console.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.font == expected_font
    assert mod.packages == WithExpr("pkgs", [RawExpr(expected_pkg)])
    assert mod.resolve_claims() == {"kbd", expected_pkg}

    cfg = emit_config(mod, source="console", prefix=mod.prefix)
    pkg_entry = cfg.get(("console", "packages"))
    assert pkg_entry is not None
    assert pkg_entry.value == WithExpr("pkgs", [RawExpr(expected_pkg)])
    assert "pkgs" in pkg_entry.arguments


def test_console_scanner_absolute_font_path_omits_packages(tmp_path: Path) -> None:
    etc = tmp_path / "etc"
    etc.mkdir(parents=True)
    (etc / "vconsole.conf").write_text(
        "FONT=/usr/share/kbd/consolefonts/ter-132n.psf.gz\n", encoding="utf-8"
    )

    mod = console.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.font == "/usr/share/kbd/consolefonts/ter-132n.psf.gz"
    assert mod.packages is None
    assert mod.resolve_claims() == {"kbd"}


@pytest.mark.parametrize(
    ("fontface", "fontsize", "expected_font"),
    [
        ("Terminus", "16x32", "ter-v32n"),
        ("TerminusBold", "8x16", "ter-v16b"),
        ("TerminusBoldVGA", "8x16", "ter-v16v"),
        ("TerminusBold", "6x12", "ter-v12n"),
        ("Terminus", "24", "ter-v24n"),
    ],
)
def test_console_scanner_debian_terminus_fontface(
    tmp_path: Path,
    fontface: str,
    fontsize: str,
    expected_font: str,
) -> None:
    default_dir = tmp_path / "etc" / "default"
    default_dir.mkdir(parents=True)
    (default_dir / "console-setup").write_text(
        f'CHARMAP="UTF-8"\nFONTFACE="{fontface}"\nFONTSIZE="{fontsize}"\n',
        encoding="utf-8",
    )

    mod = console.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.font == expected_font
    assert mod.packages == WithExpr("pkgs", [RawExpr("terminus_font")])
    assert mod.resolve_claims() == {"kbd", "terminus_font"}


def test_console_packages_claims_omit_from_system_packages(tmp_path: Path) -> None:
    etc = tmp_path / "etc"
    etc.mkdir(parents=True)
    (etc / "vconsole.conf").write_text("KEYMAP=us\nFONT=ter-132n\n", encoding="utf-8")

    pkgs = [
        ResolvedPackage(
            name="terminus_font",
            original=DiscoveredPackage("terminus-font", "arch", InstallReason.EXPLICIT),
            category="font",
        ),
        ResolvedPackage(
            name="ripgrep",
            original=DiscoveredPackage("ripgrep", "arch", InstallReason.EXPLICIT),
            category=None,
        ),
    ]
    scribe = NixScribe(
        scanners={
            "console": console,
            "environment.system_packages": system_packages,
        },
        root_path=tmp_path,
    )
    scribe.context._packages = PackageState(packages=pkgs)
    cfg = scribe.scan()

    console_pkgs = cfg.get(("console", "packages"))
    assert console_pkgs is not None
    assert console_pkgs.value == WithExpr("pkgs", [RawExpr("terminus_font")])

    sys_entry = cfg.get(("environment", "systemPackages"))
    assert sys_entry is not None
    assert isinstance(sys_entry.value, WithExpr)
    assert [item.value.code for item in sys_entry.value.body] == ["ripgrep"]

    report_asset = next(
        a.asset for a in cfg.assets if a.asset.target_filename == "packages.log"
    )
    assert "terminus_font # from arch:terminus-font (claimed by console)" in (
        report_asset.content
    )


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


@pytest.mark.nix_eval
def test_console_packages_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    etc = tmp_path / "etc"
    etc.mkdir(parents=True)
    (etc / "vconsole.conf").write_text("KEYMAP=us\nFONT=ter-132n\n", encoding="utf-8")

    mod = console.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.packages == WithExpr("pkgs", [RawExpr("terminus_font")])
    result = assert_nix_evaluates(mod)
    assert result.ok, result.error
