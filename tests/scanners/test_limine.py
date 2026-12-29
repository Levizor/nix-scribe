from collections.abc import Callable
from pathlib import Path

import pytest
from nix_scribe_tools.eval import NixEvalResult

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.modules.nixos.boot.loader.limine import Limine
from nix_scribe.scanners.boot.loader.grub import grub
from nix_scribe.scanners.boot.loader.limine import limine
from nix_scribe.scanners.boot.loader.systemd_boot import systemd_boot

MODERN_LIMINE_CONF = """\
timeout: 5
default_entry: 1
editor_enabled: yes
hash_mismatch_panic: yes
serial: yes
quiet: no
remember_last_entry: yes
wallpaper: boot():/limine/splash.png
wallpaper: boot():/limine/alt.png#abcdef1234
wallpaper: uuid(1234-5678):/ignored.png
wallpaper: boot():/../etc/passwd
wallpaper_style: centered
backdrop: 000000
interface_resolution: 1920x1080
interface_branding: CachyOS
interface_branding_colour: 00aaaa
interface_help_color: 00aa00
interface_help_colour_bright: 55ff55
interface_help_hidden: yes
graphics: yes
term_font_scale: 2x2
term_font_spacing: 1
term_palette: 1e1e2e;f38ba8;a6e3a1;f9e2af;89b4fa;f5c2e7;94e2d5;bac2de
term_palette_bright: 585b70;f38ba8;a6e3a1;f9e2af;89b4fa;f5c2e7;94e2d5;a6adc8
term_foreground: cdd6f4
term_background: 801e1e2e
term_foreground_bright: ffffff
term_background_bright: 11111b
term_margin: 32
term_margin_gradient: 8

/CachyOS
    protocol: linux
    kernel_path: boot():/vmlinuz-linux-cachyos
    resolution: 1920x1080x32

//Fallback
    protocol: linux
    kernel_path: boot():/vmlinuz-linux-cachyos
    resolution: 1920x1080x32

/Windows
    protocol: efi_chainload
    image_path: uuid(abcd):/EFI/Microsoft/Boot/bootmgfw.efi
"""


def test_limine_scanner_empty(tmp_path: Path) -> None:
    assert limine.scan(SystemContext(tmp_path)) is None


def test_limine_scanner_ignores_other_bootloaders(tmp_path: Path) -> None:
    (tmp_path / "sys/firmware/efi").mkdir(parents=True)
    (tmp_path / "boot/grub").mkdir(parents=True)
    (tmp_path / "boot/grub/grub.cfg").touch()
    (tmp_path / "boot/EFI/BOOT").mkdir(parents=True)
    (tmp_path / "boot/EFI/BOOT/BOOTX64.EFI").touch()
    (tmp_path / "boot/EFI/systemd").mkdir(parents=True)
    (tmp_path / "boot/EFI/systemd/systemd-bootx64.efi").touch()
    (tmp_path / "usr/bin").mkdir(parents=True)
    (tmp_path / "usr/bin/limine").touch()

    assert limine.scan(SystemContext(tmp_path)) is None


def test_limine_scanner_modern_conf(tmp_path: Path) -> None:
    (tmp_path / "sys/firmware/efi").mkdir(parents=True)
    limine_dir = tmp_path / "boot/limine"
    limine_dir.mkdir(parents=True)
    (limine_dir / "splash.png").write_bytes(b"\x89PNG-splash")
    (limine_dir / "alt.png").write_bytes(b"\x89PNG-alt")
    (tmp_path / "boot/limine.conf").write_text(MODERN_LIMINE_CONF, encoding="utf-8")

    mod = limine.scan(SystemContext(tmp_path))

    assert isinstance(mod, Limine)
    assert mod.enable is True
    assert mod.efiSupport is True
    assert mod.biosSupport is None
    assert mod.enableEditor is True
    assert mod.panicOnChecksumMismatch is True
    assert mod.resolution == "1920x1080x32"
    assert mod.extraConfig == "serial: yes\nquiet: no\nremember_last_entry: yes"
    assert mod.resolve_claims() == {"limine"}

    assert mod.style is not None
    assert [str(a) for a in mod.style.wallpapers] == [
        "./boot-loader-limine-splash.png",
        "./boot-loader-limine-alt.png",
    ]
    assert mod.style.wallpaperStyle == "centered"
    assert mod.style.backdrop == "000000"

    assert mod.style.interface is not None
    assert mod.style.interface.resolution == "1920x1080"
    assert mod.style.interface.branding == "CachyOS"
    assert mod.style.interface.brandingColor == "00aaaa"
    assert mod.style.interface.helpColor == "00aa00"
    assert mod.style.interface.helpColorBright == "55ff55"
    assert mod.style.interface.helpHidden is True

    assert mod.style.graphicalTerminal is not None
    assert mod.style.graphicalTerminal.enable is True
    assert mod.style.graphicalTerminal.font_scale == "2x2"
    assert mod.style.graphicalTerminal.font_spacing == 1
    assert mod.style.graphicalTerminal.foreground == "cdd6f4"
    assert mod.style.graphicalTerminal.background == "801e1e2e"
    assert mod.style.graphicalTerminal.brightForeground == "ffffff"
    assert mod.style.graphicalTerminal.brightBackground == "11111b"
    assert mod.style.graphicalTerminal.margin == 32
    assert mod.style.graphicalTerminal.marginGradient == 8

    cfg = emit_config(mod, source="boot.loader.limine", prefix=mod.prefix)
    assert cfg.get(("boot", "loader", "limine", "enable")).value is True
    assert cfg.get(("boot", "loader", "limine", "style", "backdrop")).value == "000000"
    assert (
        cfg.get(
            ("boot", "loader", "limine", "style", "graphicalTerminal", "font", "scale")
        ).value
        == "2x2"
    )
    assert len(cfg.all_assets()) == 2


def test_limine_scanner_legacy_cfg_and_bios(tmp_path: Path) -> None:
    limine_dir = tmp_path / "boot/limine"
    limine_dir.mkdir(parents=True)
    (limine_dir / "limine-bios.sys").touch()
    (tmp_path / "boot/bg.bmp").write_bytes(b"BM")
    (limine_dir / "limine.cfg").write_text(
        """\
TIMEOUT=3
EDITOR_ENABLED=no
TERM_WALLPAPER=boot():///bg.bmp
TERM_WALLPAPER_STYLE=invalid
TERM_BACKDROP=123456
INTERFACE_BRANDING=Legacy Limine
GRAPHICS=no

:Linux
    PROTOCOL=linux
    RESOLUTION=1280x720x32

:Other Linux
    PROTOCOL=linux
    RESOLUTION=1920x1080x32
""",
        encoding="utf-8",
    )

    mod = limine.scan(SystemContext(tmp_path))

    assert isinstance(mod, Limine)
    assert mod.enable is True
    assert mod.efiSupport is False
    assert mod.biosSupport is True
    assert mod.enableEditor is False
    assert mod.resolution is None
    assert mod.style is not None
    assert [str(a) for a in mod.style.wallpapers] == ["./boot-loader-limine-bg.bmp"]
    assert mod.style.wallpaperStyle is None
    assert mod.style.backdrop == "123456"
    assert mod.style.interface is not None
    assert mod.style.interface.branding == "Legacy Limine"
    assert mod.style.graphicalTerminal is not None
    assert mod.style.graphicalTerminal.enable is False


def test_limine_scanner_efi_binary_and_vendor_conf(tmp_path: Path) -> None:
    vendor_dir = tmp_path / "boot/efi/EFI/arch-limine"
    vendor_dir.mkdir(parents=True)
    (vendor_dir / "BOOTX64.EFI").touch()
    (tmp_path / "boot/efi/wall.png").write_bytes(b"\x89PNG")
    (vendor_dir / "LIMINE.CONF").write_text(
        "wallpaper: boot():/wall.png\n", encoding="utf-8"
    )

    mod = limine.scan(SystemContext(tmp_path))

    assert isinstance(mod, Limine)
    assert mod.enable is True
    assert mod.efiSupport is True
    assert mod.style is not None
    assert [str(a) for a in mod.style.wallpapers] == ["./boot-loader-limine-wall.png"]


def test_limine_scanner_efi_binary_only(tmp_path: Path) -> None:
    vendor_dir = tmp_path / "boot/efi/EFI/limine"
    vendor_dir.mkdir(parents=True)
    (vendor_dir / "BOOTX64.EFI").touch()

    mod = limine.scan(SystemContext(tmp_path))

    assert isinstance(mod, Limine)
    assert mod.enable is True
    assert mod.efiSupport is True
    assert mod.style is None


def test_limine_scanner_archinstall_efi_boot_layout(tmp_path: Path) -> None:
    # Matches archinstall with limine 12.12.0-1 (EFI/BOOT/limine.conf + UKI + /boot/loader metadata).
    boot_efi = tmp_path / "boot/EFI/BOOT"
    boot_efi.mkdir(parents=True)
    (boot_efi / "BOOTIA32.EFI").touch()
    (boot_efi / "BOOTX64.EFI").touch()
    (boot_efi / "limine.conf").write_text(
        """\
timeout: 5

/Arch Linux (linux)
    protocol: efi
    path: boot():/EFI/Linux/arch-linux.efi
    cmdline: root=PARTUUID=b4016197-244a-4a8f-ab37-2500b186b368 rw rootfstype=btrfs
""",
        encoding="utf-8",
    )
    (tmp_path / "boot/EFI/Linux").mkdir(parents=True)
    (tmp_path / "boot/EFI/Linux/arch-linux.efi").touch()
    loader_dir = tmp_path / "boot/loader"
    loader_dir.mkdir(parents=True)
    (loader_dir / "boot-secret-mixin").write_bytes(b"\x00" * 32)
    (loader_dir / "random-seed").write_bytes(b"\x00" * 32)
    (tmp_path / "boot/vmlinuz-linux").touch()

    ctx = SystemContext(tmp_path)
    mod = limine.scan(ctx)

    assert isinstance(mod, Limine)
    assert mod.enable is True
    assert mod.efiSupport is True
    assert mod.biosSupport is None
    assert mod.resolution is None
    assert mod.style is None
    assert mod.resolve_claims() == {"limine"}
    assert grub.scan(ctx) is None
    assert systemd_boot.scan(ctx) is None


def test_limine_scanner_duplicate_wallpaper_basenames(tmp_path: Path) -> None:
    (tmp_path / "boot/a").mkdir(parents=True)
    (tmp_path / "boot/b").mkdir(parents=True)
    (tmp_path / "boot/a/wall.png").write_bytes(b"first")
    (tmp_path / "boot/b/wall.png").write_bytes(b"second")
    (tmp_path / "boot/limine.conf").write_text(
        "wallpaper: boot():/a/wall.png\nwallpaper: boot():/b/wall.png\n",
        encoding="utf-8",
    )

    mod = limine.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.style is not None
    assert [str(a) for a in mod.style.wallpapers] == [
        "./boot-loader-limine-wall.png",
        "./boot-loader-limine-wall-2.png",
    ]


def test_limine_scanner_sanitized_asset_collision(tmp_path: Path) -> None:
    (tmp_path / "boot").mkdir(parents=True)
    (tmp_path / "boot/my wall.png").write_bytes(b"space")
    (tmp_path / "boot/my-wall.png").write_bytes(b"dash")
    (tmp_path / "boot/limine.conf").write_text(
        "wallpaper: boot():/my wall.png\nwallpaper: boot():/my-wall.png\n",
        encoding="utf-8",
    )

    mod = limine.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.style is not None
    assert [str(a) for a in mod.style.wallpapers] == [
        "./boot-loader-limine-my-wall.png",
        "./boot-loader-limine-my-wall-2.png",
    ]


def test_limine_scanner_dual_bios_and_efi(tmp_path: Path) -> None:
    (tmp_path / "sys/firmware/efi").mkdir(parents=True)
    (tmp_path / "boot/limine").mkdir(parents=True)
    (tmp_path / "boot/limine/limine-bios.sys").touch()

    mod = limine.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.efiSupport is True
    assert mod.biosSupport is True


def test_limine_scanner_search_precedence(tmp_path: Path) -> None:
    (tmp_path / "boot/EFI/limine").mkdir(parents=True)
    (tmp_path / "boot/EFI/BOOT").mkdir(parents=True)
    (tmp_path / "boot/limine").mkdir(parents=True)
    (tmp_path / "boot/limine.cfg").write_text("INTERFACE_BRANDING=BootRootCfg\n")
    (tmp_path / "boot/limine.conf").write_text("interface_branding: BootRoot\n")
    (tmp_path / "boot/limine/limine.conf").write_text("interface_branding: BootDir\n")
    (tmp_path / "boot/EFI/BOOT/limine.conf").write_text("interface_branding: EfiBoot\n")
    (tmp_path / "boot/EFI/limine/limine.conf").write_text(
        "interface_branding: EfiApp\n"
    )

    ctx = SystemContext(tmp_path)
    expected_order = [
        ("boot/EFI/limine/limine.conf", "EfiApp"),
        ("boot/EFI/BOOT/limine.conf", "EfiBoot"),
        ("boot/limine/limine.conf", "BootDir"),
        ("boot/limine.conf", "BootRoot"),
        ("boot/limine.cfg", "BootRootCfg"),
    ]
    for path, expected_branding in expected_order:
        mod = limine.scan(ctx)
        assert mod is not None
        assert mod.style is not None
        assert mod.style.interface is not None
        assert mod.style.interface.branding == expected_branding
        (tmp_path / path).unlink()


def test_limine_scanner_boot_efi_root_conf(tmp_path: Path) -> None:
    (tmp_path / "boot/efi").mkdir(parents=True)
    (tmp_path / "boot/efi/limine.conf").write_text(
        "interface_branding: BootEfiRoot\n", encoding="utf-8"
    )

    mod = limine.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.efiSupport is True
    assert mod.style is not None
    assert mod.style.interface is not None
    assert mod.style.interface.branding == "BootEfiRoot"


def test_limine_scanner_single_partition_bios_wallpaper_fallback(
    tmp_path: Path,
) -> None:
    limine_dir = tmp_path / "boot/limine"
    limine_dir.mkdir(parents=True)
    (limine_dir / "limine-bios.sys").touch()
    (limine_dir / "splash.png").write_bytes(b"\x89PNG-bios")
    (tmp_path / "boot/limine.conf").write_text(
        "wallpaper: boot():/boot/limine/splash.png\n", encoding="utf-8"
    )

    mod = limine.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.efiSupport is False
    assert mod.biosSupport is True
    assert mod.style is not None
    assert [str(a) for a in mod.style.wallpapers] == ["./boot-loader-limine-splash.png"]


def test_limine_scanner_skips_empty_extra_config_legacy_colors_and_partial_resolution(
    tmp_path: Path,
) -> None:
    (tmp_path / "boot").mkdir(parents=True)
    (tmp_path / "boot/limine.conf").write_text(
        """\
serial:
quiet: yes
backdrop: 0
interface_branding_colour: 6
interface_help_colour: 2
interface_help_colour_bright: 10
term_foreground: 7
term_background: 0
term_foreground_bright: 15
term_background_bright: 8

/Linux A
    protocol: linux
    resolution: 1920x1080x32

/Linux B
    protocol: linux
""",
        encoding="utf-8",
    )

    mod = limine.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.extraConfig == "quiet: yes"
    assert mod.resolution is None
    assert mod.style is None


@pytest.mark.nix_eval
def test_limine_modern_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    (tmp_path / "sys/firmware/efi").mkdir(parents=True)
    limine_dir = tmp_path / "boot/limine"
    limine_dir.mkdir(parents=True)
    (limine_dir / "splash.png").write_bytes(b"\x89PNG-splash")
    (limine_dir / "alt.png").write_bytes(b"\x89PNG-alt")
    (tmp_path / "boot/limine.conf").write_text(MODERN_LIMINE_CONF, encoding="utf-8")

    mod = limine.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok


def test_limine_scanner_skips_non_image_wallpaper_entries(tmp_path: Path) -> None:
    limine_dir = tmp_path / "boot/limine"
    limine_dir.mkdir(parents=True)
    (limine_dir / "bg.jpg").write_bytes(b"\xff\xd8\xff")
    (limine_dir / "PREVIEW.md").write_text("# preview\n", encoding="utf-8")
    (limine_dir / "credit.md").write_text("artist credit\n", encoding="utf-8")
    (tmp_path / "boot/limine.conf").write_text(
        "wallpaper: boot():/limine/bg.jpg\n"
        "wallpaper: boot():/limine/PREVIEW.md\n"
        "wallpaper: boot():/limine/credit.md\n",
        encoding="utf-8",
    )

    mod = limine.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.style is not None
    assert [str(a) for a in mod.style.wallpapers] == ["./boot-loader-limine-bg.jpg"]
