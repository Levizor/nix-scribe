from collections.abc import Callable
from pathlib import Path

import pytest
from nix_scribe_tools.eval import NixEvalResult

from nix_scribe.export.defaults import DefaultsMode, filter_defaults
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.scanners.boot.tmp import boot_tmp

VENDOR_TMP_MOUNT = """\
[Unit]
Description=Temporary Directory /tmp
Before=local-fs.target

[Mount]
What=tmpfs
Where=/tmp
Type=tmpfs
Options=mode=1777,strictatime,nosuid,nodev,size=50%,nr_inodes=1m
"""

CUSTOM_ETC_TMP_MOUNT = """\
[Unit]
Description=Temporary Directory /tmp

[Mount]
What=tmpfs
Where=/tmp
Type=tmpfs
Options=mode=1777,strictatime,nosuid,nodev,size=4G,huge=within_size
"""


def test_boot_tmp_scanner_empty(tmp_path: Path) -> None:
    assert boot_tmp.scan(SystemContext(tmp_path)) is None


def test_boot_tmp_vendor_tmp_mount_not_wanted_returns_none(tmp_path: Path) -> None:
    unit_dir = tmp_path / "usr" / "lib" / "systemd" / "system"
    unit_dir.mkdir(parents=True)
    (unit_dir / "tmp.mount").write_text(VENDOR_TMP_MOUNT, encoding="utf-8")

    assert boot_tmp.scan(SystemContext(tmp_path)) is None


def test_boot_tmp_vendor_tmp_mount_defaults(tmp_path: Path) -> None:
    unit_dir = tmp_path / "usr" / "lib" / "systemd" / "system"
    unit_dir.mkdir(parents=True)
    (unit_dir / "tmp.mount").write_text(VENDOR_TMP_MOUNT, encoding="utf-8")
    wants_dir = unit_dir / "local-fs.target.wants"
    wants_dir.mkdir()
    (wants_dir / "tmp.mount").symlink_to("../tmp.mount")

    mod = boot_tmp.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.useTmpfs
    assert mod.tmpfsSize == "50%"
    assert mod.tmpfsHugeMemoryPages is None
    assert mod.cleanOnBoot is None
    assert mod.resolve_claims() == set()

    cfg = emit_config(mod, source="boot.tmp", prefix=mod.prefix)
    filtered, _ = filter_defaults(cfg, mode=DefaultsMode.KEEP_ENABLE)
    assert filtered.get(("boot", "tmp", "useTmpfs")).value
    assert filtered.get(("boot", "tmp", "tmpfsSize")) is None


def test_boot_tmp_masked_in_etc_disables_tmpfs(tmp_path: Path) -> None:
    vendor_dir = tmp_path / "usr" / "lib" / "systemd" / "system"
    vendor_dir.mkdir(parents=True)
    (vendor_dir / "tmp.mount").write_text(VENDOR_TMP_MOUNT, encoding="utf-8")
    wants_dir = vendor_dir / "local-fs.target.wants"
    wants_dir.mkdir()
    (wants_dir / "tmp.mount").symlink_to("../tmp.mount")

    etc_dir = tmp_path / "etc" / "systemd" / "system"
    etc_dir.mkdir(parents=True)
    (etc_dir / "tmp.mount").symlink_to("/dev/null")

    (tmp_path / "etc" / "fstab").write_text(
        "tmpfs /tmp tmpfs defaults,size=2G 0 0\n", encoding="utf-8"
    )

    assert boot_tmp.scan(SystemContext(tmp_path)) is None


def test_boot_tmp_etc_mount_overrides_vendor_and_fstab(tmp_path: Path) -> None:
    vendor_dir = tmp_path / "usr" / "lib" / "systemd" / "system"
    vendor_dir.mkdir(parents=True)
    (vendor_dir / "tmp.mount").write_text(VENDOR_TMP_MOUNT, encoding="utf-8")

    etc_dir = tmp_path / "etc" / "systemd" / "system"
    etc_dir.mkdir(parents=True)
    (etc_dir / "tmp.mount").write_text(CUSTOM_ETC_TMP_MOUNT, encoding="utf-8")

    (tmp_path / "etc" / "fstab").write_text(
        "/dev/sda3 /tmp ext4 defaults 0 2\n", encoding="utf-8"
    )

    mod = boot_tmp.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.useTmpfs
    assert mod.tmpfsSize == "4G"
    assert mod.tmpfsHugeMemoryPages == "within_size"

    cfg = emit_config(mod, source="boot.tmp", prefix=mod.prefix)
    assert cfg.get(("boot", "tmp", "useTmpfs")).value
    assert cfg.get(("boot", "tmp", "tmpfsSize")).value == "4G"
    assert cfg.get(("boot", "tmp", "tmpfsHugeMemoryPages")).value == "within_size"


def test_boot_tmp_fstab_tmpfs_entry(tmp_path: Path) -> None:
    etc_dir = tmp_path / "etc"
    etc_dir.mkdir(parents=True)
    (etc_dir / "fstab").write_text(
        "UUID=abcd / ext4 defaults 0 1\n"
        "tmpfs /tmp tmpfs rw,nosuid,nodev,size=25%,huge=advise 0 0\n",
        encoding="utf-8",
    )

    mod = boot_tmp.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.useTmpfs
    assert mod.tmpfsSize == "25%"
    assert mod.tmpfsHugeMemoryPages == "advise"


def test_boot_tmp_fstab_disk_mount_overrides_vendor_tmp_mount(tmp_path: Path) -> None:
    vendor_dir = tmp_path / "usr" / "lib" / "systemd" / "system"
    vendor_dir.mkdir(parents=True)
    (vendor_dir / "tmp.mount").write_text(VENDOR_TMP_MOUNT, encoding="utf-8")
    wants_dir = vendor_dir / "local-fs.target.wants"
    wants_dir.mkdir()
    (wants_dir / "tmp.mount").symlink_to("../tmp.mount")

    etc_dir = tmp_path / "etc"
    etc_dir.mkdir(parents=True)
    (etc_dir / "fstab").write_text(
        "UUID=1234 /tmp ext4 defaults,noexec 0 2\n", encoding="utf-8"
    )

    assert boot_tmp.scan(SystemContext(tmp_path)) is None


def test_boot_tmp_fstab_noauto_ignored(tmp_path: Path) -> None:
    etc_dir = tmp_path / "etc"
    etc_dir.mkdir(parents=True)
    (etc_dir / "fstab").write_text(
        "tmpfs /tmp tmpfs defaults,noauto,size=2G 0 0\n", encoding="utf-8"
    )

    assert boot_tmp.scan(SystemContext(tmp_path)) is None


def test_boot_tmp_dropin_overrides_options(tmp_path: Path) -> None:
    vendor_dir = tmp_path / "usr" / "lib" / "systemd" / "system"
    vendor_dir.mkdir(parents=True)
    (vendor_dir / "tmp.mount").write_text(VENDOR_TMP_MOUNT, encoding="utf-8")
    wants_dir = vendor_dir / "local-fs.target.wants"
    wants_dir.mkdir()
    (wants_dir / "tmp.mount").symlink_to("../tmp.mount")

    dropin_dir = tmp_path / "etc" / "systemd" / "system" / "tmp.mount.d"
    dropin_dir.mkdir(parents=True)
    (dropin_dir / "10-size.conf").write_text(
        "[Mount]\nOptions=mode=1777,nosuid,nodev,size=8G,huge=always\n",
        encoding="utf-8",
    )
    (dropin_dir / "99-ignored.bak").write_text(
        "[Mount]\nOptions=size=1G\n",
        encoding="utf-8",
    )

    mod = boot_tmp.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.useTmpfs
    assert mod.tmpfsSize == "8G"
    assert mod.tmpfsHugeMemoryPages == "always"


def test_boot_tmp_dropin_basename_masking(tmp_path: Path) -> None:
    vendor_dir = tmp_path / "usr" / "lib" / "systemd" / "system"
    vendor_dir.mkdir(parents=True)
    (vendor_dir / "tmp.mount").write_text(VENDOR_TMP_MOUNT, encoding="utf-8")
    wants_dir = vendor_dir / "local-fs.target.wants"
    wants_dir.mkdir()
    (wants_dir / "tmp.mount").symlink_to("../tmp.mount")

    vendor_dropin = vendor_dir / "tmp.mount.d"
    vendor_dropin.mkdir()
    (vendor_dropin / "10-size.conf").write_text(
        "[Mount]\nOptions=mode=1777,size=2G,huge=always\n",
        encoding="utf-8",
    )

    etc_dropin = tmp_path / "etc" / "systemd" / "system" / "tmp.mount.d"
    etc_dropin.mkdir(parents=True)
    (etc_dropin / "10-size.conf").symlink_to("/dev/null")

    mod = boot_tmp.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.useTmpfs
    assert mod.tmpfsSize == "50%"
    assert mod.tmpfsHugeMemoryPages is None


def test_boot_tmp_dropin_lexicographic_order_across_dirs(tmp_path: Path) -> None:
    vendor_dir = tmp_path / "usr" / "lib" / "systemd" / "system"
    vendor_dir.mkdir(parents=True)
    (vendor_dir / "tmp.mount").write_text(VENDOR_TMP_MOUNT, encoding="utf-8")
    wants_dir = vendor_dir / "local-fs.target.wants"
    wants_dir.mkdir()
    (wants_dir / "tmp.mount").symlink_to("../tmp.mount")

    etc_dropin = tmp_path / "etc" / "systemd" / "system" / "tmp.mount.d"
    etc_dropin.mkdir(parents=True)
    (etc_dropin / "10-size.conf").write_text(
        "[Mount]\nOptions=mode=1777,size=2G,huge=always\n",
        encoding="utf-8",
    )

    vendor_dropin = vendor_dir / "tmp.mount.d"
    vendor_dropin.mkdir()
    (vendor_dropin / "20-override.conf").write_text(
        "[Mount]\nOptions=mode=1777,size=6G\n",
        encoding="utf-8",
    )

    mod = boot_tmp.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.useTmpfs
    assert mod.tmpfsSize == "6G"
    assert mod.tmpfsHugeMemoryPages is None


def test_boot_tmp_invalid_huge_mode_ignored(tmp_path: Path) -> None:
    etc_dir = tmp_path / "etc"
    etc_dir.mkdir(parents=True)
    (etc_dir / "fstab").write_text(
        "tmpfs /tmp tmpfs defaults,size=2G,huge=bogus 0 0\n", encoding="utf-8"
    )

    mod = boot_tmp.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.useTmpfs
    assert mod.tmpfsSize == "2G"
    assert mod.tmpfsHugeMemoryPages is None


def test_boot_tmp_clean_on_boot_from_tmpfiles(tmp_path: Path) -> None:
    tmpfiles_dir = tmp_path / "etc" / "tmpfiles.d"
    tmpfiles_dir.mkdir(parents=True)
    (tmpfiles_dir / "tmp.conf").write_text(
        "D! /tmp 1777 root root -\n", encoding="utf-8"
    )

    mod = boot_tmp.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.cleanOnBoot is True
    assert mod.useTmpfs is None


def test_boot_tmp_tmpfiles_q_rule_does_not_enable_clean_on_boot(tmp_path: Path) -> None:
    vendor_tmpfiles = tmp_path / "usr" / "lib" / "tmpfiles.d"
    vendor_tmpfiles.mkdir(parents=True)
    (vendor_tmpfiles / "tmp.conf").write_text(
        "q /tmp 1777 root root 10d\n", encoding="utf-8"
    )

    assert boot_tmp.scan(SystemContext(tmp_path)) is None


def test_boot_tmp_tmpfiles_etc_shadows_and_masks_vendor(tmp_path: Path) -> None:
    vendor_tmpfiles = tmp_path / "usr" / "lib" / "tmpfiles.d"
    vendor_tmpfiles.mkdir(parents=True)
    (vendor_tmpfiles / "tmp.conf").write_text(
        "D /tmp 1777 root root -\n", encoding="utf-8"
    )

    etc_tmpfiles = tmp_path / "etc" / "tmpfiles.d"
    etc_tmpfiles.mkdir(parents=True)
    (etc_tmpfiles / "tmp.conf").symlink_to("/dev/null")

    assert boot_tmp.scan(SystemContext(tmp_path)) is None


def test_boot_tmp_tmpfiles_recursive_remove_rule(tmp_path: Path) -> None:
    vendor_tmpfiles = tmp_path / "usr" / "lib" / "tmpfiles.d"
    vendor_tmpfiles.mkdir(parents=True)
    (vendor_tmpfiles / "tmp.conf").write_text(
        "q /tmp 1777 root root 10d\n", encoding="utf-8"
    )

    etc_tmpfiles = tmp_path / "etc" / "tmpfiles.d"
    etc_tmpfiles.mkdir(parents=True)
    (etc_tmpfiles / "z-clean-tmp.conf").write_text("R! /tmp/*\n", encoding="utf-8")

    mod = boot_tmp.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.cleanOnBoot is True


def test_boot_tmp_unescapes_systemd_percent_in_size(tmp_path: Path) -> None:
    unit_dir = tmp_path / "usr" / "lib" / "systemd" / "system"
    unit_dir.mkdir(parents=True)
    wants_dir = unit_dir / "local-fs.target.wants"
    wants_dir.mkdir()
    (wants_dir / "tmp.mount").symlink_to("../tmp.mount")

    (unit_dir / "tmp.mount").write_text(
        "[Mount]\nType=tmpfs\nOptions=mode=1777,size=50%%\n", encoding="utf-8"
    )
    mod_default = boot_tmp.scan(SystemContext(tmp_path))
    assert mod_default is not None
    assert mod_default.useTmpfs
    assert mod_default.tmpfsSize == "50%"
    filtered, _ = filter_defaults(
        emit_config(mod_default, source="boot.tmp", prefix=mod_default.prefix),
        mode=DefaultsMode.KEEP_ENABLE,
    )
    assert filtered.get(("boot", "tmp", "tmpfsSize")) is None

    (unit_dir / "tmp.mount").write_text(
        "[Mount]\nType=tmpfs\nOptions=mode=1777,size=75%%\n", encoding="utf-8"
    )
    mod_custom = boot_tmp.scan(SystemContext(tmp_path))
    assert mod_custom is not None
    assert mod_custom.useTmpfs
    assert mod_custom.tmpfsSize == "75%"


def test_boot_tmp_dropin_unescapes_percent_and_overrides_fstab(tmp_path: Path) -> None:
    etc_dir = tmp_path / "etc"
    etc_dir.mkdir(parents=True)
    (etc_dir / "fstab").write_text(
        "tmpfs /tmp tmpfs defaults,size=2G 0 0\n", encoding="utf-8"
    )
    dropin_dir = etc_dir / "systemd" / "system" / "tmp.mount.d"
    dropin_dir.mkdir(parents=True)
    (dropin_dir / "10-size.conf").write_text(
        "[Mount]\nOptions=mode=1777,size=60%%\n", encoding="utf-8"
    )

    mod = boot_tmp.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.useTmpfs
    assert mod.tmpfsSize == "60%"


@pytest.mark.nix_eval
def test_boot_tmp_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    etc_dir = tmp_path / "etc" / "systemd" / "system"
    etc_dir.mkdir(parents=True)
    (etc_dir / "tmp.mount").write_text(CUSTOM_ETC_TMP_MOUNT, encoding="utf-8")
    wants_dir = etc_dir / "local-fs.target.wants"
    wants_dir.mkdir()
    (wants_dir / "tmp.mount").symlink_to("../tmp.mount")

    tmpfiles_dir = tmp_path / "etc" / "tmpfiles.d"
    tmpfiles_dir.mkdir(parents=True)
    (tmpfiles_dir / "tmp.conf").write_text(
        "D! /tmp 1777 root root -\n", encoding="utf-8"
    )

    mod = boot_tmp.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
