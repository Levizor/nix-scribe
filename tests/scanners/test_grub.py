from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.modules.nixos.boot.loader.grub import Grub
from nix_scribe.scanners.boot.loader.grub import grub
from nix_scribe.tools.eval import NixEvalResult

MOCK_GRUB_DEFAULT = """
GRUB_TIMEOUT=10
GRUB_TIMEOUT_STYLE=menu
GRUB_DEFAULT=saved
GRUB_DISABLE_OS_PROBER=false
GRUB_ENABLE_CRYPTODISK=y
GRUB_BACKGROUND="/boot/grub/background.png"
"""


def test_grub_scanner_empty(tmp_path):
    context = SystemContext(tmp_path)
    assert grub.scan(context) is None


def test_grub_scanner_efi(tmp_path):
    assert grub.scan
    (tmp_path / "etc/default").mkdir(parents=True)
    (tmp_path / "boot/grub").mkdir(parents=True)
    (tmp_path / "sys/firmware/efi").mkdir(parents=True)
    (tmp_path / "boot/grub/background.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (tmp_path / "boot/grub/grub.cfg").touch()
    (tmp_path / "bin").mkdir(parents=True)
    (tmp_path / "bin/grub-install").touch()
    (tmp_path / "etc/default/grub").write_text(MOCK_GRUB_DEFAULT)
    (tmp_path / "etc/fstab").write_text("/dev/sda1 / zfs defaults 0 0\n")

    context = SystemContext(tmp_path)
    mod = grub.scan(context)

    assert isinstance(mod, Grub)
    assert mod.enable is True
    assert mod.efiSupport is True
    assert mod.device == "nodev"
    assert mod.timeoutStyle == "menu"
    assert mod.default == "saved"
    assert mod.zfsSupport is True
    assert mod.useOSProber is True
    assert mod.enableCryptodisk is True
    assert mod.splashImage is not None
    assert str(mod.splashImage) == "./boot-loader-grub-background.png"
    assert mod.splashImage.content == b"\x89PNG\r\n\x1a\n"
    assert mod.resolve_claims() == {"grub2"}

    cfg = mod.to_config()
    assert cfg.get(("boot", "loader", "grub", "enable")).value is True
    assert cfg.get(("boot", "loader", "grub", "efiSupport")).value is True
    assert cfg.get(("boot", "loader", "grub", "device")).value == "nodev"
    assert cfg.get(("boot", "loader", "grub", "useOSProber")).value is True
    assert cfg.get(("boot", "loader", "grub", "enableCryptodisk")).value is True
    assert (
        str(cfg.get(("boot", "loader", "grub", "splashImage")).value)
        == "./boot-loader-grub-background.png"
    )
    assert mod.splashImage in cfg.all_assets()


def test_grub_scanner_bios(tmp_path, monkeypatch):
    assert grub.scan
    (tmp_path / "etc/default").mkdir(parents=True)
    (tmp_path / "boot/grub").mkdir(parents=True)
    (tmp_path / "boot/grub/grub.cfg").touch()
    (tmp_path / "etc/default/grub").write_text("GRUB_TIMEOUT=5")

    context = SystemContext(tmp_path)
    monkeypatch.setattr(
        context, "find_executable_path", lambda x: "/usr/bin/grub-install"
    )

    mod = grub.scan(context)

    assert isinstance(mod, Grub)
    assert mod.enable is True
    assert not mod.efiSupport


def test_grub_scanner_non_grub_efi_system(tmp_path):
    (tmp_path / "sys/firmware/efi").mkdir(parents=True)
    (tmp_path / "boot/efi/EFI/limine").mkdir(parents=True)
    (tmp_path / "boot/efi/EFI/limine/BOOTX64.EFI").touch()
    (tmp_path / "boot/EFI/systemd").mkdir(parents=True)
    (tmp_path / "boot/EFI/systemd/systemd-bootx64.efi").touch()
    (tmp_path / "boot/grub").mkdir(parents=True)
    (tmp_path / "etc/default").mkdir(parents=True)
    (tmp_path / "etc/default/grub").write_text(MOCK_GRUB_DEFAULT)
    (tmp_path / "usr/bin").mkdir(parents=True)
    (tmp_path / "usr/bin/grub-install").touch()
    (tmp_path / "usr/bin/grub-mkconfig").touch()

    context = SystemContext(tmp_path)
    assert grub.scan(context) is None


def test_grub_scanner_grub2_config(tmp_path):
    (tmp_path / "boot/grub2").mkdir(parents=True)
    (tmp_path / "boot/grub2/grub.cfg").touch()

    context = SystemContext(tmp_path)
    mod = grub.scan(context)

    assert isinstance(mod, Grub)
    assert mod.enable is True
    assert not mod.efiSupport


def test_grub_scanner_efi_binary_only(tmp_path):
    (tmp_path / "sys/firmware/efi").mkdir(parents=True)
    (tmp_path / "boot/efi/EFI/arch").mkdir(parents=True)
    (tmp_path / "boot/efi/EFI/arch/grubx64.efi").touch()

    context = SystemContext(tmp_path)
    mod = grub.scan(context)

    assert isinstance(mod, Grub)
    assert mod.enable is True
    assert mod.efiSupport is True
    assert mod.device == "nodev"


def test_grub_scanner_numeric_default_is_string(tmp_path):
    (tmp_path / "boot/grub").mkdir(parents=True)
    (tmp_path / "boot/grub/grub.cfg").touch()
    (tmp_path / "etc/default").mkdir(parents=True)
    (tmp_path / "etc/default/grub").write_text("GRUB_DEFAULT=0\n")

    mod = grub.scan(SystemContext(tmp_path))

    assert isinstance(mod, Grub)
    assert mod.default == "0"


@pytest.mark.nix_eval
def test_grub_efi_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    (tmp_path / "sys/firmware/efi").mkdir(parents=True)
    (tmp_path / "boot/grub").mkdir(parents=True)
    (tmp_path / "boot/grub/grub.cfg").touch()
    (tmp_path / "etc/default").mkdir(parents=True)
    (tmp_path / "etc/default/grub").write_text(
        "GRUB_DEFAULT=0\nGRUB_DISABLE_OS_PROBER=false\n"
    )

    mod = grub.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
