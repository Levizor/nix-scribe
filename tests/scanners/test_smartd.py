from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.services.smartd import smartd
from nix_scribe.tools.eval import NixEvalResult

UBUNTU_SMARTD_CONF = """\
# Sample configuration file for smartd.  See man smartd.conf.
DEVICESCAN -d removable -n standby -m root -M exec /usr/share/smartmontools/smartd-runner
#/dev/sda -a -o on -S on -s (S/../.././02|L/../../6/03)
"""

FEDORA_SMARTD_CONF = """\
# Sample configuration file for smartd.  See man smartd.conf.
DEVICESCAN -H -m root -M exec /usr/libexec/smartmontools/smartdnotify -n standby,10,q
"""

EXPLICIT_DEVICES_CONF = """\
DEFAULT -a -I 194 -m admin@example.com
/dev/sda -d sat -o on -M daily
/dev/nvme0
"""


def _enable_unit(root: Path, unit_name: str) -> None:
    unit_dir = root / "usr" / "lib" / "systemd" / "system"
    unit_dir.mkdir(parents=True, exist_ok=True)
    unit_file = unit_dir / unit_name
    unit_file.write_text("[Unit]\nDescription=SMART Daemon\n", encoding="utf-8")

    wants_dir = root / "etc" / "systemd" / "system" / "multi-user.target.wants"
    wants_dir.mkdir(parents=True, exist_ok=True)
    (wants_dir / unit_name).symlink_to(f"/usr/lib/systemd/system/{unit_name}")


def test_smartd_scanner_discovered() -> None:
    scanners = ScannerLoader().discover()
    assert "services.smartd" in scanners


def test_smartd_scanner_empty(tmp_path: Path) -> None:
    assert smartd.scan(SystemContext(tmp_path)) is None


def test_smartd_scanner_config_without_enabled_unit(tmp_path: Path) -> None:
    conf = tmp_path / "etc" / "smartd.conf"
    conf.parent.mkdir(parents=True, exist_ok=True)
    conf.write_text(UBUNTU_SMARTD_CONF, encoding="utf-8")

    assert smartd.scan(SystemContext(tmp_path)) is None


def test_smartd_scanner_enabled_without_config(tmp_path: Path) -> None:
    _enable_unit(tmp_path, "smartd.service")

    mod = smartd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.autodetect is None
    assert mod.devices == []
    assert mod.resolve_claims() == {"smartmontools"}


def test_smartd_scanner_ubuntu_layout(tmp_path: Path) -> None:
    _enable_unit(tmp_path, "smartmontools.service")
    conf = tmp_path / "etc" / "smartd.conf"
    conf.parent.mkdir(parents=True, exist_ok=True)
    conf.write_text(UBUNTU_SMARTD_CONF, encoding="utf-8")

    mod = smartd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.autodetect is True
    assert mod.defaults_autodetected == "-d removable -n standby"
    assert mod.devices == []
    assert mod.resolve_claims() == {"smartmontools"}

    cfg = emit_config(mod, source="services.smartd", prefix=mod.prefix)
    assert cfg.get(("services", "smartd", "enable")).value is True
    assert cfg.get(("services", "smartd", "autodetect")).value is True
    assert (
        cfg.get(("services", "smartd", "defaults", "autodetected")).value
        == "-d removable -n standby"
    )


def test_smartd_scanner_fedora_layout(tmp_path: Path) -> None:
    _enable_unit(tmp_path, "smartd.service")
    conf = tmp_path / "etc" / "smartmontools" / "smartd.conf"
    conf.parent.mkdir(parents=True, exist_ok=True)
    conf.write_text(FEDORA_SMARTD_CONF, encoding="utf-8")

    mod = smartd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.autodetect is True
    assert mod.defaults_autodetected == "-H -n standby,10,q"


def test_smartd_scanner_explicit_devices_disables_autodetect(tmp_path: Path) -> None:
    _enable_unit(tmp_path, "smartd.service")
    conf = tmp_path / "etc" / "smartd.conf"
    conf.parent.mkdir(parents=True, exist_ok=True)
    conf.write_text(EXPLICIT_DEVICES_CONF, encoding="utf-8")

    mod = smartd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.autodetect is False
    assert mod.defaults_monitored == "-a -I 194"
    assert mod.devices == [
        {"device": "/dev/sda", "options": "-d sat -o on"},
        {"device": "/dev/nvme0"},
    ]


@pytest.mark.nix_eval
def test_smartd_evaluates_against_nixos_devicescan(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _enable_unit(tmp_path, "smartd.service")
    conf = tmp_path / "etc" / "smartd.conf"
    conf.parent.mkdir(parents=True, exist_ok=True)
    conf.write_text(UBUNTU_SMARTD_CONF, encoding="utf-8")

    mod = smartd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok


@pytest.mark.nix_eval
def test_smartd_evaluates_against_nixos_explicit_devices(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _enable_unit(tmp_path, "smartd.service")
    conf = tmp_path / "etc" / "smartd.conf"
    conf.parent.mkdir(parents=True, exist_ok=True)
    conf.write_text(EXPLICIT_DEVICES_CONF, encoding="utf-8")

    mod = smartd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
