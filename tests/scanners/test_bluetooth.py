from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.scanners.hardware.bluetooth import bluetooth
from nix_scribe.tools.eval import NixEvalResult

STOCK_MAIN_CONF = """\
[General]
#Name = BlueZ
#Class = 0x000100
#ControllerMode = dual
#FastConnectable = false

[Policy]
#AutoEnable=true
"""

STOCK_INPUT_CONF = """\
[General]
#IdleTimeout=0
#UserspaceHID=true
#ClassicBondedOnly=true
"""

STOCK_NETWORK_CONF = """\
[General]
#DisableSecurity=true
"""

CUSTOM_MAIN_CONF = """\
[General]
Name = Workstation
Class = 0x000100
DiscoverableTimeout = 0
ControllerMode = bredr
FastConnectable = true
Experimental = true

[Policy]
AutoEnable = false
ReconnectAttempts = 7
"""

CUSTOM_INPUT_CONF = """\
[General]
IdleTimeout = 30
UserspaceHID = persist
ClassicBondedOnly = true
"""

CUSTOM_NETWORK_CONF = """\
[General]
DisableSecurity = true
"""


def _install_unit(tmp_path: Path) -> Path:
    unit_dir = tmp_path / "usr" / "lib" / "systemd" / "system"
    unit_dir.mkdir(parents=True, exist_ok=True)
    unit_file = unit_dir / "bluetooth.service"
    unit_file.write_text("[Unit]\nDescription=Bluetooth service\n", encoding="utf-8")
    return unit_file


def _enable_unit_wants(tmp_path: Path) -> None:
    _install_unit(tmp_path)
    wants_dir = tmp_path / "etc" / "systemd" / "system" / "bluetooth.target.wants"
    wants_dir.mkdir(parents=True, exist_ok=True)
    (wants_dir / "bluetooth.service").symlink_to(
        "/usr/lib/systemd/system/bluetooth.service"
    )


def _enable_unit_alias(tmp_path: Path) -> None:
    _install_unit(tmp_path)
    etc_systemd = tmp_path / "etc" / "systemd" / "system"
    etc_systemd.mkdir(parents=True, exist_ok=True)
    (etc_systemd / "dbus-org.bluez.service").symlink_to(
        "/usr/lib/systemd/system/bluetooth.service"
    )


def _write_bluetooth_conf(tmp_path: Path, filename: str, content: str) -> None:
    bt_dir = tmp_path / "etc" / "bluetooth"
    bt_dir.mkdir(parents=True, exist_ok=True)
    (bt_dir / filename).write_text(content, encoding="utf-8")


def test_bluetooth_scanner_empty(tmp_path: Path) -> None:
    assert bluetooth.scan(SystemContext(tmp_path)) is None


def test_bluetooth_scanner_installed_but_disabled(tmp_path: Path) -> None:
    _install_unit(tmp_path)
    _write_bluetooth_conf(tmp_path, "main.conf", CUSTOM_MAIN_CONF)

    assert bluetooth.scan(SystemContext(tmp_path)) is None


def test_bluetooth_scanner_masked_service(tmp_path: Path) -> None:
    _enable_unit_wants(tmp_path)
    etc_systemd = tmp_path / "etc" / "systemd" / "system"
    (etc_systemd / "bluetooth.service").symlink_to("/dev/null")

    assert bluetooth.scan(SystemContext(tmp_path)) is None


def test_bluetooth_scanner_enabled_with_stock_configs(tmp_path: Path) -> None:
    _enable_unit_wants(tmp_path)
    _write_bluetooth_conf(tmp_path, "main.conf", STOCK_MAIN_CONF)
    _write_bluetooth_conf(tmp_path, "input.conf", STOCK_INPUT_CONF)
    _write_bluetooth_conf(tmp_path, "network.conf", STOCK_NETWORK_CONF)

    mod = bluetooth.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.powerOnBoot is None
    assert mod.settings == {}
    assert mod.input == {}
    assert mod.network == {}
    assert mod.resolve_claims() == {"bluez"}

    cfg = emit_config(mod, source="hardware.bluetooth", prefix=mod.prefix)
    assert cfg.get(("hardware", "bluetooth", "enable")).value is True
    assert cfg.get(("hardware", "bluetooth", "powerOnBoot")) is None
    assert cfg.get(("hardware", "bluetooth", "settings")) is None
    assert cfg.get(("hardware", "bluetooth", "input")) is None
    assert cfg.get(("hardware", "bluetooth", "network")) is None


def test_bluetooth_scanner_enabled_via_dbus_alias(tmp_path: Path) -> None:
    _enable_unit_alias(tmp_path)

    mod = bluetooth.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.resolve_claims() == {"bluez"}


def test_bluetooth_scanner_custom_configs(tmp_path: Path) -> None:
    _enable_unit_wants(tmp_path)
    _write_bluetooth_conf(tmp_path, "main.conf", CUSTOM_MAIN_CONF)
    _write_bluetooth_conf(tmp_path, "input.conf", CUSTOM_INPUT_CONF)
    _write_bluetooth_conf(tmp_path, "network.conf", CUSTOM_NETWORK_CONF)

    mod = bluetooth.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.powerOnBoot is False
    assert mod.settings == {
        "General": {
            "Name": "Workstation",
            "Class": "0x000100",
            "DiscoverableTimeout": 0,
            "ControllerMode": "bredr",
            "FastConnectable": True,
            "Experimental": True,
        },
        "Policy": {
            "ReconnectAttempts": 7,
        },
    }
    assert mod.input == {
        "General": {
            "IdleTimeout": 30,
            "UserspaceHID": "persist",
            "ClassicBondedOnly": True,
        }
    }
    assert mod.network == {
        "General": {
            "DisableSecurity": True,
        }
    }
    assert mod.resolve_claims() == {"bluez"}

    cfg = emit_config(mod, source="hardware.bluetooth", prefix=mod.prefix)
    assert cfg.get(("hardware", "bluetooth", "enable")).value is True
    assert cfg.get(("hardware", "bluetooth", "powerOnBoot")).value is False
    assert (
        cfg.get(
            ("hardware", "bluetooth", "settings", "General", "ControllerMode")
        ).value
        == "bredr"
    )
    assert (
        cfg.get(("hardware", "bluetooth", "settings", "General", "Class")).value
        == "0x000100"
    )
    assert (
        cfg.get(
            ("hardware", "bluetooth", "settings", "Policy", "ReconnectAttempts")
        ).value
        == 7
    )
    assert (
        cfg.get(("hardware", "bluetooth", "settings", "Policy", "AutoEnable")) is None
    )
    assert (
        cfg.get(("hardware", "bluetooth", "input", "General", "IdleTimeout")).value
        == 30
    )
    assert (
        cfg.get(("hardware", "bluetooth", "input", "General", "UserspaceHID")).value
        == "persist"
    )
    assert (
        cfg.get(
            ("hardware", "bluetooth", "network", "General", "DisableSecurity")
        ).value
        is True
    )


def test_bluetooth_scanner_policy_auto_enable_only(tmp_path: Path) -> None:
    _enable_unit_wants(tmp_path)
    _write_bluetooth_conf(tmp_path, "main.conf", "[Policy]\nAutoEnable = true\n")

    mod = bluetooth.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.powerOnBoot is True
    assert mod.settings == {}


def test_bluetooth_scanner_invalid_auto_enable_ignored(tmp_path: Path) -> None:
    _enable_unit_wants(tmp_path)
    _write_bluetooth_conf(tmp_path, "main.conf", "[Policy]\nAutoEnable = maybe\n")

    mod = bluetooth.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.powerOnBoot is None
    assert mod.settings == {}


def test_bluetooth_scanner_malformed_main_conf_still_enables(tmp_path: Path) -> None:
    _enable_unit_wants(tmp_path)
    _write_bluetooth_conf(tmp_path, "main.conf", "ControllerMode = bredr\n")
    _write_bluetooth_conf(tmp_path, "network.conf", CUSTOM_NETWORK_CONF)

    mod = bluetooth.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.settings == {}
    assert mod.network == {"General": {"DisableSecurity": True}}


@pytest.mark.nix_eval
def test_bluetooth_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _enable_unit_wants(tmp_path)
    _write_bluetooth_conf(tmp_path, "main.conf", CUSTOM_MAIN_CONF)
    _write_bluetooth_conf(tmp_path, "input.conf", CUSTOM_INPUT_CONF)
    _write_bluetooth_conf(tmp_path, "network.conf", CUSTOM_NETWORK_CONF)

    mod = bluetooth.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
