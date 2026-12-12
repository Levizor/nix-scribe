from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.scanners.services.udisks2 import udisks2
from nix_scribe.tools.eval import NixEvalResult

STOCK_UDISKS2_CONF = """\
[udisks2]
# Comma separated list of modules to load.
# Use asterisk to load all the modules.
modules=*
# Valid options are 'ondemand' or 'onstartup'.
modules_load_preference=ondemand

[defaults]
# Valid options are 'luks1' or 'luks2'
encryption=luks2
"""

CUSTOM_UDISKS2_CONF = """\
[udisks2]
modules=zram, iscsi
modules_load_preference=onstartup

[defaults]
encryption=luks1
"""

MOUNT_OPTIONS_CONF = """\
[defaults]
defaults=noatime
ntfs:ntfs3_defaults=uid=$UID,gid=$GID
vfat_defaults=uid=$UID,gid=$GID,shortname=mixed,utf8=1,showexec,flush

[/dev/disk/by-uuid/18afd8f0-0d86-4d96-8de0-5f92d2ee9800]
vfat_defaults=uid=$UID,gid=$GID,noexec
"""

DRIVE_CONF = """\
[ATA]
StandbyTimeout=50
WriteCacheEnabled=true
"""

SHARED_MOUNT_UDEV_RULE = """\
# Mount removable filesystems under /media
ENV{ID_FS_USAGE}=="filesystem|other|crypto", ENV{UDISKS_FILESYSTEM_SHARED}="1"
"""


def _install_udisks2_unit(root: Path) -> None:
    unit_dir = root / "usr" / "lib" / "systemd" / "system"
    unit_dir.mkdir(parents=True, exist_ok=True)
    (unit_dir / "udisks2.service").write_text(
        "[Unit]\nDescription=Disk Manager\n\n[Service]\nType=dbus\n"
        "BusName=org.freedesktop.UDisks2\nExecStart=/usr/libexec/udisks2/udisksd\n",
        encoding="utf-8",
    )


def test_udisks2_scanner_empty(tmp_path: Path) -> None:
    assert udisks2.scan(SystemContext(tmp_path)) is None


def test_udisks2_scanner_masked_unit(tmp_path: Path) -> None:
    _install_udisks2_unit(tmp_path)
    etc_systemd = tmp_path / "etc" / "systemd" / "system"
    etc_systemd.mkdir(parents=True)
    (etc_systemd / "udisks2.service").symlink_to("/dev/null")

    conf_dir = tmp_path / "etc" / "udisks2"
    conf_dir.mkdir(parents=True)
    (conf_dir / "udisks2.conf").write_text(CUSTOM_UDISKS2_CONF, encoding="utf-8")

    assert udisks2.scan(SystemContext(tmp_path)) is None


def test_udisks2_scanner_stock_defaults(tmp_path: Path) -> None:
    _install_udisks2_unit(tmp_path)
    conf_dir = tmp_path / "etc" / "udisks2"
    conf_dir.mkdir(parents=True)
    (conf_dir / "udisks2.conf").write_text(STOCK_UDISKS2_CONF, encoding="utf-8")
    (conf_dir / "mount_options.conf.example").write_text(
        MOUNT_OPTIONS_CONF, encoding="utf-8"
    )
    (conf_dir / "modules.conf.d").mkdir()

    mod = udisks2.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.mountOnMedia is None
    assert mod.settings == {}
    assert mod.resolve_claims() == {"udisks"}

    cfg = emit_config(mod, source="services.udisks2", prefix=mod.prefix)
    assert cfg.get(("services", "udisks2", "enable")).value is True
    assert cfg.get(("services", "udisks2", "mountOnMedia")) is None
    assert cfg.get(("services", "udisks2", "settings")) is None


def test_udisks2_scanner_custom_configs_and_mount_on_media(tmp_path: Path) -> None:
    _install_udisks2_unit(tmp_path)
    conf_dir = tmp_path / "etc" / "udisks2"
    conf_dir.mkdir(parents=True)
    (conf_dir / "udisks2.conf").write_text(CUSTOM_UDISKS2_CONF, encoding="utf-8")
    (conf_dir / "mount_options.conf").write_text(MOUNT_OPTIONS_CONF, encoding="utf-8")
    (conf_dir / "WDC-WD10EZEX-60M2NA0-WD-WCC3F3SJ0698.conf").write_text(
        DRIVE_CONF, encoding="utf-8"
    )

    udev_dir = tmp_path / "etc" / "udev" / "rules.d"
    udev_dir.mkdir(parents=True)
    (udev_dir / "99-udisks2.rules").write_text(SHARED_MOUNT_UDEV_RULE, encoding="utf-8")

    mod = udisks2.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.mountOnMedia is True
    assert mod.settings == {
        "udisks2.conf": {
            "udisks2": {
                "modules": ["zram", "iscsi"],
                "modules_load_preference": "onstartup",
            },
            "defaults": {
                "encryption": "luks1",
            },
        },
        "mount_options.conf": {
            "defaults": {
                "defaults": "noatime",
                "ntfs:ntfs3_defaults": "uid=$UID,gid=$GID",
                "vfat_defaults": "uid=$UID,gid=$GID,shortname=mixed,utf8=1,showexec,flush",
            },
            "/dev/disk/by-uuid/18afd8f0-0d86-4d96-8de0-5f92d2ee9800": {
                "vfat_defaults": "uid=$UID,gid=$GID,noexec",
            },
        },
        "WDC-WD10EZEX-60M2NA0-WD-WCC3F3SJ0698.conf": {
            "ATA": {
                "StandbyTimeout": 50,
                "WriteCacheEnabled": True,
            },
        },
    }

    cfg = emit_config(mod, source="services.udisks2", prefix=mod.prefix)
    assert cfg.get(("services", "udisks2", "enable")).value is True
    assert cfg.get(("services", "udisks2", "mountOnMedia")).value is True
    assert cfg.get(
        ("services", "udisks2", "settings", "udisks2.conf", "udisks2", "modules")
    ).value == ["zram", "iscsi"]
    assert (
        cfg.get(
            (
                "services",
                "udisks2",
                "settings",
                "mount_options.conf",
                "defaults",
                "ntfs:ntfs3_defaults",
            )
        ).value
        == "uid=$UID,gid=$GID"
    )
    assert (
        cfg.get(
            (
                "services",
                "udisks2",
                "settings",
                "WDC-WD10EZEX-60M2NA0-WD-WCC3F3SJ0698.conf",
                "ATA",
                "StandbyTimeout",
            )
        ).value
        == 50
    )


def test_udisks2_scanner_partial_override_strips_defaults(tmp_path: Path) -> None:
    _install_udisks2_unit(tmp_path)
    conf_dir = tmp_path / "etc" / "udisks2"
    conf_dir.mkdir(parents=True)
    (conf_dir / "udisks2.conf").write_text(
        "[udisks2]\nmodules=*\nmodules_load_preference=ondemand\n\n"
        "[defaults]\nencryption=luks1\n",
        encoding="utf-8",
    )

    mod = udisks2.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.settings == {
        "udisks2.conf": {
            "defaults": {
                "encryption": "luks1",
            },
        },
    }


def test_udisks2_scanner_empty_modules_value(tmp_path: Path) -> None:
    _install_udisks2_unit(tmp_path)
    conf_dir = tmp_path / "etc" / "udisks2"
    conf_dir.mkdir(parents=True)
    (conf_dir / "udisks2.conf").write_text(
        "[udisks2]\nmodules=\n",
        encoding="utf-8",
    )

    mod = udisks2.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.settings == {
        "udisks2.conf": {
            "udisks2": {
                "modules": "",
            },
        },
    }


def test_udisks2_scanner_udev_edge_cases(tmp_path: Path) -> None:
    _install_udisks2_unit(tmp_path)
    udev_dir = tmp_path / "etc" / "udev" / "rules.d"
    udev_dir.mkdir(parents=True)

    # Commented-out rule and device-specific rule must not trigger global mountOnMedia
    (udev_dir / "50-commented.rules").write_text(
        '# ENV{UDISKS_FILESYSTEM_SHARED}="1"\n'
        'ENV{ID_FS_UUID}=="1234-5678", ENV{UDISKS_FILESYSTEM_SHARED}="1"\n',
        encoding="utf-8",
    )
    mod = udisks2.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.mountOnMedia is None

    # Line-continued global rule enables mountOnMedia
    (udev_dir / "80-shared.rules").write_text(
        'ENV{ID_FS_USAGE}=="filesystem", \\\n  ENV{UDISKS_FILESYSTEM_SHARED}="1"\n',
        encoding="utf-8",
    )
    mod = udisks2.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.mountOnMedia is True

    # Later rule resetting to 0 disables mountOnMedia
    (udev_dir / "99-override.rules").write_text(
        'ENV{ID_FS_USAGE}=="filesystem", ENV{UDISKS_FILESYSTEM_SHARED}="0"\n',
        encoding="utf-8",
    )
    mod = udisks2.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.mountOnMedia is None


def test_udisks2_scanner_skips_malformed_conf(tmp_path: Path) -> None:
    _install_udisks2_unit(tmp_path)
    conf_dir = tmp_path / "etc" / "udisks2"
    conf_dir.mkdir(parents=True)
    (conf_dir / "broken.conf").write_text("not_in_a_section=1\n", encoding="utf-8")
    (conf_dir / "drive.conf").write_text(DRIVE_CONF, encoding="utf-8")

    mod = udisks2.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.settings == {
        "drive.conf": {
            "ATA": {
                "StandbyTimeout": 50,
                "WriteCacheEnabled": True,
            },
        },
    }


@pytest.mark.nix_eval
def test_udisks2_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _install_udisks2_unit(tmp_path)
    conf_dir = tmp_path / "etc" / "udisks2"
    conf_dir.mkdir(parents=True)
    (conf_dir / "udisks2.conf").write_text(CUSTOM_UDISKS2_CONF, encoding="utf-8")
    (conf_dir / "mount_options.conf").write_text(MOUNT_OPTIONS_CONF, encoding="utf-8")
    (conf_dir / "WDC-WD10EZEX-60M2NA0-WD-WCC3F3SJ0698.conf").write_text(
        DRIVE_CONF, encoding="utf-8"
    )

    udev_dir = tmp_path / "etc" / "udev" / "rules.d"
    udev_dir.mkdir(parents=True)
    (udev_dir / "99-udisks2.rules").write_text(SHARED_MOUNT_UDEV_RULE, encoding="utf-8")

    mod = udisks2.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok


@pytest.mark.nix_eval
def test_udisks2_empty_modules_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _install_udisks2_unit(tmp_path)
    conf_dir = tmp_path / "etc" / "udisks2"
    conf_dir.mkdir(parents=True)
    (conf_dir / "udisks2.conf").write_text("[udisks2]\nmodules=\n", encoding="utf-8")

    mod = udisks2.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
