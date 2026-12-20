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


def test_initrd_scanner_fedora_dracut_force_drivers_only(tmp_path: Path) -> None:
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
    assert mod.resolve_claims() == set()

    cfg = emit_config(mod, source="boot.initrd", prefix=mod.prefix)
    assert cfg.get(("boot", "initrd", "kernelModules")).value == [
        "vfio",
        "vfio_iommu_type1",
        "vfio_pci",
    ]
    assert cfg.get(("boot", "initrd", "availableKernelModules")) is None


def test_initrd_scanner_ubuntu_initramfs_tools(tmp_path: Path) -> None:
    modules_file = tmp_path / "etc" / "initramfs-tools" / "modules"
    modules_file.parent.mkdir(parents=True)
    modules_file.write_text(UBUNTU_INITRAMFS_MODULES, encoding="utf-8")

    mod = initrd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.kernelModules == ["fbcon", "loop", "virtio_net"]
    assert mod.resolve_claims() == set()


def test_initrd_scanner_deduplicates_and_sorts_across_sources(tmp_path: Path) -> None:
    etc = tmp_path / "etc"
    (etc / "initramfs-tools").mkdir(parents=True)
    (etc / "mkinitcpio.conf").write_text("MODULES=(vfio_pci btrfs)\n", encoding="utf-8")
    (etc / "dracut.conf").write_text(
        'force_drivers+=" amdgpu btrfs "\n', encoding="utf-8"
    )
    (etc / "initramfs-tools" / "modules").write_text(
        "vfio_pci\nvirtio_net\n", encoding="utf-8"
    )

    mod = initrd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.kernelModules == ["amdgpu", "btrfs", "vfio_pci", "virtio_net"]


@pytest.mark.nix_eval
def test_initrd_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    etc = tmp_path / "etc"
    (etc / "dracut.conf.d").mkdir(parents=True)
    (etc / "dracut.conf").write_text(FEDORA_DRACUT, encoding="utf-8")

    mod = initrd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
