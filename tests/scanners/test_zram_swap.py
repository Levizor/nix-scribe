from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.scanners.zram_swap.zram_swap import zram_swap
from nix_scribe.tools.eval import NixEvalResult

FEDORA_VENDOR_CONF = """\
[zram0]
zram-size = min(ram, 8192)
"""

FULL_ZRAM_GENERATOR_CONF = """\
[zram0]
zram-size = min(ram / 2, 4096)
compression-algorithm = lz4
swap-priority = 100
writeback-device = /dev/zvol/tank/swap-writeback
"""

MULTI_DEVICE_CONF = """\
[zram0]
zram-size = ram / 2
compression-algorithm = zstd
swap-priority = 100
writeback-device = /dev/zvol/tank/swap-writeback

[zram1]
zram-size = ram / 2

[zram2]
fs-type = ext2
mount-point = /tmp
zram-size = 1024
"""

UBUNTU_ZRAMSWAP_DEFAULT = """\
ALGO=lz4
PERCENT=60
PRIORITY=100
"""


def _enable_unit(tmp_path: Path, unit_name: str) -> None:
    unit_dir = tmp_path / "usr" / "lib" / "systemd" / "system"
    unit_dir.mkdir(parents=True, exist_ok=True)
    (unit_dir / unit_name).write_text("[Unit]\nDescription=zram\n", encoding="utf-8")

    wants_dir = tmp_path / "etc" / "systemd" / "system" / "multi-user.target.wants"
    wants_dir.mkdir(parents=True, exist_ok=True)
    (wants_dir / unit_name).symlink_to(f"/usr/lib/systemd/system/{unit_name}")


def test_zram_swap_empty(tmp_path: Path) -> None:
    assert zram_swap.scan(SystemContext(tmp_path)) is None


def test_zram_swap_fedora_vendor_default(tmp_path: Path) -> None:
    vendor_dir = tmp_path / "usr" / "lib" / "systemd"
    vendor_dir.mkdir(parents=True)
    (vendor_dir / "zram-generator.conf").write_text(
        FEDORA_VENDOR_CONF, encoding="utf-8"
    )

    mod = zram_swap.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.memoryPercent == 100
    assert mod.memoryMax == 8192 * 1024 * 1024
    assert mod.algorithm is None
    assert mod.priority is None
    assert mod.swapDevices is None
    assert mod.resolve_claims() == {"zram-generator"}

    cfg = emit_config(mod, source="zram_swap", prefix=mod.prefix)
    assert cfg.get(("zramSwap", "enable")).value is True
    assert cfg.get(("zramSwap", "memoryPercent")).value == 100
    assert cfg.get(("zramSwap", "memoryMax")).value == 8192 * 1024 * 1024


def test_zram_swap_etc_empty_file_disables_vendor_default(tmp_path: Path) -> None:
    vendor_dir = tmp_path / "usr" / "lib" / "systemd"
    vendor_dir.mkdir(parents=True)
    (vendor_dir / "zram-generator.conf").write_text(
        FEDORA_VENDOR_CONF, encoding="utf-8"
    )

    etc_dir = tmp_path / "etc" / "systemd"
    etc_dir.mkdir(parents=True)
    (etc_dir / "zram-generator.conf").write_text("", encoding="utf-8")

    assert zram_swap.scan(SystemContext(tmp_path)) is None


def test_zram_swap_etc_dev_null_symlink_disables_vendor_default(
    tmp_path: Path,
) -> None:
    vendor_dir = tmp_path / "usr" / "lib" / "systemd"
    vendor_dir.mkdir(parents=True)
    (vendor_dir / "zram-generator.conf").write_text(
        FEDORA_VENDOR_CONF, encoding="utf-8"
    )

    etc_dir = tmp_path / "etc" / "systemd"
    etc_dir.mkdir(parents=True)
    (etc_dir / "zram-generator.conf").symlink_to("/dev/null")

    assert zram_swap.scan(SystemContext(tmp_path)) is None


def test_zram_swap_dropin_overrides_main_config(tmp_path: Path) -> None:
    vendor_dir = tmp_path / "usr" / "lib" / "systemd"
    vendor_dir.mkdir(parents=True)
    (vendor_dir / "zram-generator.conf").write_text(
        FEDORA_VENDOR_CONF, encoding="utf-8"
    )

    dropin_dir = tmp_path / "etc" / "systemd" / "zram-generator.conf.d"
    dropin_dir.mkdir(parents=True)
    (dropin_dir / "10-custom.conf").write_text(
        "[zram0]\ncompression-algorithm = 842\nswap-priority = 100\n",
        encoding="utf-8",
    )

    mod = zram_swap.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.memoryPercent == 100
    assert mod.memoryMax == 8192 * 1024 * 1024
    assert mod.algorithm == "842"
    assert mod.priority == 100


def test_zram_swap_dropin_dev_null_masks_vendor_dropin(tmp_path: Path) -> None:
    vendor_dropin_dir = tmp_path / "usr" / "lib" / "systemd" / "zram-generator.conf.d"
    vendor_dropin_dir.mkdir(parents=True)
    (vendor_dropin_dir / "10-zram.conf").write_text(
        FEDORA_VENDOR_CONF, encoding="utf-8"
    )

    etc_dropin_dir = tmp_path / "etc" / "systemd" / "zram-generator.conf.d"
    etc_dropin_dir.mkdir(parents=True)
    (etc_dropin_dir / "10-zram.conf").symlink_to("/dev/null")

    assert zram_swap.scan(SystemContext(tmp_path)) is None


def test_zram_swap_dropin_cross_directory_basename_ordering(tmp_path: Path) -> None:
    etc_dropin_dir = tmp_path / "etc" / "systemd" / "zram-generator.conf.d"
    local_dropin_dir = (
        tmp_path / "usr" / "local" / "lib" / "systemd" / "zram-generator.conf.d"
    )
    vendor_dropin_dir = tmp_path / "usr" / "lib" / "systemd" / "zram-generator.conf.d"
    etc_dropin_dir.mkdir(parents=True)
    local_dropin_dir.mkdir(parents=True)
    vendor_dropin_dir.mkdir(parents=True)

    (etc_dropin_dir / "10-early.conf").write_text(
        "[zram0]\nzram-size = ram / 2\ncompression-algorithm = lz4\nswap-priority = 50\n",
        encoding="utf-8",
    )
    (local_dropin_dir / "10-early.conf").write_text(
        "[zram0]\ncompression-algorithm = lzo\nswap-priority = 10\n",
        encoding="utf-8",
    )
    (local_dropin_dir / "15-mid.conf").write_text(
        "[zram0]\nswap-priority = 75\n",
        encoding="utf-8",
    )
    (vendor_dropin_dir / "15-mid.conf").write_text(
        "[zram0]\nswap-priority = 25\n",
        encoding="utf-8",
    )
    (vendor_dropin_dir / "20-late.conf").write_text(
        "[zram0]\ncompression-algorithm = zstd\n",
        encoding="utf-8",
    )

    mod = zram_swap.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.memoryPercent == 50
    assert mod.priority == 75
    assert mod.algorithm == "zstd"


def test_zram_swap_full_options(tmp_path: Path) -> None:
    etc_dir = tmp_path / "etc" / "systemd"
    etc_dir.mkdir(parents=True)
    (etc_dir / "zram-generator.conf").write_text(
        FULL_ZRAM_GENERATOR_CONF, encoding="utf-8"
    )

    mod = zram_swap.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.memoryPercent == 50
    assert mod.memoryMax == 4096 * 1024 * 1024
    assert mod.algorithm == "lz4"
    assert mod.priority == 100
    assert mod.writebackDevice == "/dev/zvol/tank/swap-writeback"
    assert mod.swapDevices is None


def test_zram_swap_multiple_devices_skips_non_swap_and_writeback(
    tmp_path: Path,
) -> None:
    etc_dir = tmp_path / "etc" / "systemd"
    etc_dir.mkdir(parents=True)
    (etc_dir / "zram-generator.conf").write_text(MULTI_DEVICE_CONF, encoding="utf-8")

    mod = zram_swap.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.swapDevices == 2
    assert mod.memoryPercent == 50
    assert mod.algorithm == "zstd"
    assert mod.priority == 100
    assert mod.writebackDevice is None


def test_zram_swap_non_swap_only_returns_none(tmp_path: Path) -> None:
    etc_dir = tmp_path / "etc" / "systemd"
    etc_dir.mkdir(parents=True)
    (etc_dir / "zram-generator.conf").write_text(
        "[zram0]\nmount-point = /tmp\nzram-size = 1024\n",
        encoding="utf-8",
    )

    assert zram_swap.scan(SystemContext(tmp_path)) is None


def test_zram_swap_deprecated_fraction_and_max_size(tmp_path: Path) -> None:
    etc_dir = tmp_path / "etc" / "systemd"
    etc_dir.mkdir(parents=True)
    (etc_dir / "zram-generator.conf").write_text(
        "[zram0]\nzram-fraction = 0.25\nmax-zram-size = 2048\n",
        encoding="utf-8",
    )

    mod = zram_swap.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.memoryPercent == 25
    assert mod.memoryMax == 2048 * 1024 * 1024


def test_zram_swap_ubuntu_zram_tools(tmp_path: Path) -> None:
    _enable_unit(tmp_path, "zramswap.service")
    default_dir = tmp_path / "etc" / "default"
    default_dir.mkdir(parents=True)
    (default_dir / "zramswap").write_text(UBUNTU_ZRAMSWAP_DEFAULT, encoding="utf-8")

    mod = zram_swap.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.algorithm == "lz4"
    assert mod.memoryPercent == 60
    assert mod.priority == 100
    assert mod.memoryMax is None


def test_zram_swap_ubuntu_zram_tools_size_only(tmp_path: Path) -> None:
    _enable_unit(tmp_path, "zramswap.service")
    default_dir = tmp_path / "etc" / "default"
    default_dir.mkdir(parents=True)
    (default_dir / "zramswap").write_text("SIZE=512\n", encoding="utf-8")

    mod = zram_swap.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.memoryMax == 512 * 1024 * 1024
    assert mod.memoryPercent is None


def test_zram_swap_ubuntu_zram_tools_disabled_returns_none(tmp_path: Path) -> None:
    default_dir = tmp_path / "etc" / "default"
    default_dir.mkdir(parents=True)
    (default_dir / "zramswap").write_text(UBUNTU_ZRAMSWAP_DEFAULT, encoding="utf-8")

    assert zram_swap.scan(SystemContext(tmp_path)) is None


@pytest.mark.nix_eval
def test_zram_swap_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    etc_dir = tmp_path / "etc" / "systemd"
    etc_dir.mkdir(parents=True)
    (etc_dir / "zram-generator.conf").write_text(
        FULL_ZRAM_GENERATOR_CONF, encoding="utf-8"
    )

    mod = zram_swap.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok


@pytest.mark.nix_eval
def test_zram_swap_multi_device_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    etc_dir = tmp_path / "etc" / "systemd"
    etc_dir.mkdir(parents=True)
    (etc_dir / "zram-generator.conf").write_text(MULTI_DEVICE_CONF, encoding="utf-8")

    mod = zram_swap.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
