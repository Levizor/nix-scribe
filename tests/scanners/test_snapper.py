from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.services.snapper import snapper
from nix_scribe.tools.eval import NixEvalResult

ROOT_CONFIG = """\
# subvolume to snapshot
SUBVOLUME="/"

# filesystem type
FSTYPE="btrfs"

# users and groups allowed to work with config
ALLOW_USERS="alice bob"
ALLOW_GROUPS=""

# run daily number cleanup
NUMBER_CLEANUP="yes"
NUMBER_MIN_AGE="1800"
NUMBER_LIMIT="10"
NUMBER_LIMIT_IMPORTANT="1"

# create hourly snapshots
TIMELINE_CREATE="yes"
TIMELINE_CLEANUP="yes"
TIMELINE_LIMIT_HOURLY="5"
TIMELINE_LIMIT_DAILY="7"
TIMELINE_LIMIT_WEEKLY="0"
TIMELINE_LIMIT_MONTHLY="6-12"
"""

HOME_CONFIG = """\
SUBVOLUME="/home"
FSTYPE="btrfs"
TIMELINE_CREATE="no"
TIMELINE_CLEANUP="yes"
"""

TIMELINE_TIMER = """\
[Timer]
OnCalendar=*:0/30
Persistent=true
"""

CLEANUP_TIMER = """\
[Timer]
OnBootSec=10m
OnUnitActiveSec=12h
"""


def _write_config(root: Path, name: str, content: str) -> None:
    conf_dir = root / "etc" / "snapper" / "configs"
    conf_dir.mkdir(parents=True, exist_ok=True)
    (conf_dir / name).write_text(content, encoding="utf-8")


def _write_unit(root: Path, unit: str, content: str, *, enable: bool = False) -> None:
    unit_dir = root / "usr" / "lib" / "systemd" / "system"
    unit_dir.mkdir(parents=True, exist_ok=True)
    unit_path = unit_dir / unit
    unit_path.write_text(content, encoding="utf-8")
    if enable:
        wants_dir = root / "etc" / "systemd" / "system" / "timers.target.wants"
        wants_dir.mkdir(parents=True, exist_ok=True)
        (wants_dir / unit).symlink_to(f"/usr/lib/systemd/system/{unit}")


def test_snapper_scanner_is_discovered() -> None:
    scanners = ScannerLoader().discover()
    assert "services.snapper" in scanners


def test_snapper_scanner_empty(tmp_path: Path) -> None:
    assert snapper.scan(SystemContext(tmp_path)) is None


def test_snapper_scanner_timers_only_returns_none(tmp_path: Path) -> None:
    _write_unit(tmp_path, "snapper-timeline.timer", TIMELINE_TIMER, enable=True)
    _write_unit(tmp_path, "snapper-cleanup.timer", CLEANUP_TIMER, enable=True)
    _write_unit(tmp_path, "snapper-boot.timer", "[Timer]\n", enable=True)
    assert snapper.scan(SystemContext(tmp_path)) is None


def test_snapper_scanner_skips_invalid_configs(tmp_path: Path) -> None:
    _write_config(tmp_path, "no-subvol", 'FSTYPE="btrfs"\n')
    _write_config(tmp_path, "relative", 'SUBVOLUME="home"\nFSTYPE="btrfs"\n')
    _write_config(tmp_path, "ext4", 'SUBVOLUME="/data"\nFSTYPE="ext4"\n')
    assert snapper.scan(SystemContext(tmp_path)) is None


def test_snapper_scanner_full(tmp_path: Path) -> None:
    _write_config(tmp_path, "root", ROOT_CONFIG)
    _write_config(tmp_path, "home", HOME_CONFIG)
    _write_unit(tmp_path, "snapper-timeline.timer", TIMELINE_TIMER, enable=True)
    _write_unit(tmp_path, "snapper-cleanup.timer", CLEANUP_TIMER, enable=True)
    _write_unit(tmp_path, "snapper-boot.timer", "[Timer]\n", enable=True)

    mod = snapper.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.resolve_claims() == {"snapper"}
    assert mod.snapshotInterval == "*:0/30"
    assert mod.persistentTimer is True
    assert mod.cleanupInterval == "12h"
    assert mod.snapshotRootOnBoot is True

    root_cfg = mod.configs["root"]
    assert root_cfg["SUBVOLUME"] == "/"
    assert root_cfg["FSTYPE"] == "btrfs"
    assert root_cfg["ALLOW_USERS"] == ["alice", "bob"]
    assert "ALLOW_GROUPS" not in root_cfg
    assert root_cfg["NUMBER_CLEANUP"] is True
    assert root_cfg["NUMBER_MIN_AGE"] == 1800
    assert root_cfg["NUMBER_LIMIT"] == 10
    assert root_cfg["NUMBER_LIMIT_IMPORTANT"] == 1
    assert root_cfg["TIMELINE_CREATE"] is True
    assert root_cfg["TIMELINE_CLEANUP"] is True
    assert root_cfg["TIMELINE_LIMIT_HOURLY"] == 5
    assert root_cfg["TIMELINE_LIMIT_DAILY"] == 7
    assert root_cfg["TIMELINE_LIMIT_WEEKLY"] == 0
    assert root_cfg["TIMELINE_LIMIT_MONTHLY"] == "6-12"

    home_cfg = mod.configs["home"]
    assert home_cfg == {
        "SUBVOLUME": "/home",
        "FSTYPE": "btrfs",
        "TIMELINE_CREATE": False,
        "TIMELINE_CLEANUP": True,
    }

    cfg = emit_config(mod, source="services.snapper", prefix=mod.prefix)
    assert cfg.get(("services", "snapper", "snapshotInterval")).value == "*:0/30"
    assert cfg.get(("services", "snapper", "persistentTimer")).value is True
    assert cfg.get(("services", "snapper", "cleanupInterval")).value == "12h"
    assert cfg.get(("services", "snapper", "snapshotRootOnBoot")).value is True


@pytest.mark.nix_eval
def test_snapper_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _write_config(tmp_path, "root", ROOT_CONFIG)
    _write_config(tmp_path, "home", HOME_CONFIG)
    _write_unit(tmp_path, "snapper-timeline.timer", TIMELINE_TIMER, enable=True)
    _write_unit(tmp_path, "snapper-cleanup.timer", CLEANUP_TIMER, enable=True)
    _write_unit(tmp_path, "snapper-boot.timer", "[Timer]\n", enable=True)

    mod = snapper.scan(SystemContext(tmp_path))
    assert mod is not None
    result = assert_nix_evaluates(mod)
    assert result.ok, result.stderr
