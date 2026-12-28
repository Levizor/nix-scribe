from nix_scribe.lib.context import SystemContext
from nix_scribe.modules.nixos.boot.loader.systemd_boot import SystemdBoot
from nix_scribe.scanners.boot.loader.systemd_boot import systemd_boot

MOCK_LOADER_CONF_EXTENDED = """
# /boot/loader/loader.conf
default nixos-generation-1.conf
console-mode max
editor no
sort-key custom-sort
xbootldr-mount-point /boot
"""


def test_systemd_boot_scanner_empty(tmp_path):
    context = SystemContext(tmp_path)
    assert systemd_boot.scan(context) is None


def test_systemd_boot_scanner_with_files(tmp_path):
    loader_dir = tmp_path / "boot/loader"
    loader_dir.mkdir(parents=True)
    (loader_dir / "loader.conf").write_text(MOCK_LOADER_CONF_EXTENDED)

    context = SystemContext(tmp_path)
    mod = systemd_boot.scan(context)

    assert isinstance(mod, SystemdBoot)
    assert mod.enable is True
    assert mod.consoleMode == "max"
    assert mod.editor is False
    assert mod.sortKey == "custom-sort"
    assert mod.xbootldrMountPoint == "/boot"

    cfg = mod.to_config()
    assert cfg.get(("boot", "loader", "systemd-boot", "enable")).value is True
    assert cfg.get(("boot", "loader", "systemd-boot", "consoleMode")).value == "max"
    assert cfg.get(("boot", "loader", "systemd-boot", "editor")).value is False
    assert cfg.get(("boot", "loader", "systemd-boot", "sortKey")).value == "custom-sort"
    assert (
        cfg.get(("boot", "loader", "systemd-boot", "xbootldrMountPoint")).value
        == "/boot"
    )


def test_systemd_boot_ignores_grub_bls_entries_only(tmp_path):
    # Fedora uses GRUB2 with BLS, so /boot/loader/entries exists without systemd-boot.
    entries_dir = tmp_path / "boot/loader/entries"
    entries_dir.mkdir(parents=True)
    (entries_dir / "fedora.conf").write_text("title Fedora Linux\n")

    assert systemd_boot.scan(SystemContext(tmp_path)) is None


def test_systemd_boot_ignores_generic_fallback_efi_and_seed(tmp_path):
    # Limine installs to /boot/EFI/BOOT/BOOTX64.EFI and systemd creates /boot/loader seed files.
    boot_efi = tmp_path / "boot/EFI/BOOT"
    boot_efi.mkdir(parents=True)
    (boot_efi / "BOOTX64.EFI").touch()
    loader_dir = tmp_path / "boot/loader"
    loader_dir.mkdir(parents=True)
    (loader_dir / "boot-secret-mixin").touch()
    (loader_dir / "random-seed").touch()

    assert systemd_boot.scan(SystemContext(tmp_path)) is None


def test_systemd_boot_preserves_numeric_console_mode_as_string(tmp_path):
    loader_dir = tmp_path / "boot/loader"
    loader_dir.mkdir(parents=True)
    (loader_dir / "loader.conf").write_text("console-mode 0\n", encoding="utf-8")

    mod = systemd_boot.scan(SystemContext(tmp_path))
    assert isinstance(mod, SystemdBoot)
    assert mod.consoleMode == "0"
