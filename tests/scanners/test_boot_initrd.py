from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.scanners.boot.initrd import initrd
from nix_scribe.tools.eval import NixEvalResult

ARCH_MKINITCPIO = """\
# /etc/mkinitcpio.conf
MODULES=(btrfs nvidia nvidia_modeset)
HOOKS=(base systemd autodetect modconf block sd-encrypt filesystems fsck)
"""

FEDORA_DRACUT = """\
# /etc/dracut.conf
add_drivers+=" nvme ext4 "
force_drivers+=" vfio vfio_pci "
"""

UBUNTU_INITRAMFS_MODULES = """\
# /etc/initramfs-tools/modules
fbcon
loop max_loop=8
# comment
virtio_net
"""

CRYPTTAB_SAMPLE = """\
# /etc/crypttab
cryptroot UUID=11111111-2222-3333-4444-555555555555 none luks,discard,no-read-workqueue,no-write-workqueue,timeout=120
cryptdata PARTUUID=aaaa-bbbb /etc/keys/data.key header=/root/header.img,keyfile-offset=512,keyfile-size=4096,keyfile-timeout=10s,try-empty-password=true,no-read-workqueue
cryptlabel LABEL=secret - tpm2-device=auto
swap UUID=99999999-8888-7777-6666-555555555555 /dev/urandom swap,discard
plaindev /dev/sdb1 /etc/keys/plain.key plain
"""


def test_initrd_scanner_empty(tmp_path: Path) -> None:
    context = SystemContext(tmp_path)
    assert initrd.scan(context) is None


def test_initrd_scanner_arch_mkinitcpio_and_dropin(tmp_path: Path) -> None:
    etc = tmp_path / "etc"
    dropin = etc / "mkinitcpio.conf.d"
    dropin.mkdir(parents=True)
    (etc / "mkinitcpio.conf").write_text(ARCH_MKINITCPIO, encoding="utf-8")
    (dropin / "10-vfio.conf").write_text(
        "MODULES+=(vfio_pci btrfs)\n", encoding="utf-8"
    )

    mod = initrd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.kernelModules == ["btrfs", "nvidia", "nvidia_modeset", "vfio_pci"]
    assert mod.availableKernelModules == []
    assert mod.luks is None
    assert mod.resolve_claims() == set()


def test_initrd_scanner_mkinitcpio_dropin_override(tmp_path: Path) -> None:
    etc = tmp_path / "etc"
    dropin = etc / "mkinitcpio.conf.d"
    dropin.mkdir(parents=True)
    (etc / "mkinitcpio.conf").write_text("MODULES=(ext4 ahci)\n", encoding="utf-8")
    (dropin / "99-override.conf").write_text("MODULES=(btrfs)\n", encoding="utf-8")

    mod = initrd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.kernelModules == ["btrfs"]


def test_initrd_scanner_fedora_dracut(tmp_path: Path) -> None:
    etc = tmp_path / "etc"
    dropin = etc / "dracut.conf.d"
    dropin.mkdir(parents=True)
    (etc / "dracut.conf").write_text(FEDORA_DRACUT, encoding="utf-8")
    (dropin / "10-extra.conf").write_text(
        'add_drivers+=" dm_mod "\nforce_drivers+=" vfio_iommu_type1 "\n',
        encoding="utf-8",
    )

    mod = initrd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.kernelModules == ["vfio", "vfio_iommu_type1", "vfio_pci"]
    assert mod.availableKernelModules == ["dm_mod", "ext4", "nvme"]
    assert mod.resolve_claims() == set()


def test_initrd_scanner_ubuntu_initramfs_tools(tmp_path: Path) -> None:
    modules_file = tmp_path / "etc" / "initramfs-tools" / "modules"
    modules_file.parent.mkdir(parents=True)
    modules_file.write_text(UBUNTU_INITRAMFS_MODULES, encoding="utf-8")

    mod = initrd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.kernelModules == ["fbcon", "loop", "virtio_net"]
    assert mod.resolve_claims() == set()


def test_initrd_scanner_crypttab_and_claims(tmp_path: Path) -> None:
    etc = tmp_path / "etc"
    etc.mkdir(parents=True)
    (etc / "crypttab").write_text(CRYPTTAB_SAMPLE, encoding="utf-8")

    mod = initrd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.luks is not None
    assert set(mod.luks.devices.keys()) == {"cryptroot", "cryptdata", "cryptlabel"}
    assert mod.resolve_claims() == {"cryptsetup"}

    root = mod.luks.devices["cryptroot"]
    assert root.device == "/dev/disk/by-uuid/11111111-2222-3333-4444-555555555555"
    assert root.keyFile is None
    assert root.allowDiscards is True
    assert root.bypassWorkqueues is True
    assert root.crypttabExtraOpts == ["luks", "timeout=120"]

    data = mod.luks.devices["cryptdata"]
    assert data.device == "/dev/disk/by-partuuid/aaaa-bbbb"
    assert data.keyFile == "/etc/keys/data.key"
    assert data.header == "/root/header.img"
    assert data.keyFileOffset == 512
    assert data.keyFileSize == 4096
    assert data.keyFileTimeout == 10
    assert data.tryEmptyPassphrase is True
    assert data.bypassWorkqueues is None
    assert data.crypttabExtraOpts == ["no-read-workqueue"]

    label = mod.luks.devices["cryptlabel"]
    assert label.device == "/dev/disk/by-label/secret"
    assert label.keyFile is None
    assert label.crypttabExtraOpts == ["tpm2-device=auto"]

    cfg = emit_config(mod, source="boot.initrd", prefix=mod.prefix)
    assert (
        cfg.get(("boot", "initrd", "luks", "devices", "cryptroot", "device")).value
        == "/dev/disk/by-uuid/11111111-2222-3333-4444-555555555555"
    )
    assert (
        cfg.get(
            ("boot", "initrd", "luks", "devices", "cryptroot", "allowDiscards")
        ).value
        is True
    )
    assert (
        cfg.get(
            ("boot", "initrd", "luks", "devices", "cryptroot", "bypassWorkqueues")
        ).value
        is True
    )


def test_initrd_scanner_crypttab_initramfs_takes_precedence(tmp_path: Path) -> None:
    etc = tmp_path / "etc"
    etc.mkdir(parents=True)
    (etc / "crypttab.initramfs").write_text(
        "earlyroot UUID=aaaa-1111 none luks,discard\n", encoding="utf-8"
    )
    (etc / "crypttab").write_text(
        "laterdata UUID=bbbb-2222 /etc/keys/data.key luks\n", encoding="utf-8"
    )

    mod = initrd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.luks is not None
    assert list(mod.luks.devices.keys()) == ["earlyroot"]


@pytest.mark.nix_eval
def test_initrd_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    etc = tmp_path / "etc"
    (etc / "dracut.conf.d").mkdir(parents=True)
    (etc / "dracut.conf").write_text(FEDORA_DRACUT, encoding="utf-8")
    (etc / "crypttab").write_text(CRYPTTAB_SAMPLE, encoding="utf-8")

    mod = initrd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
