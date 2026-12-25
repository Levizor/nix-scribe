from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.services.fwupd import fwupd
from nix_scribe.tools.eval import NixEvalResult

STOCK_FWUPD_CONF = """\
[fwupd]
# use `man 5 fwupd.conf` for documentation
"""

CUSTOM_FWUPD_CONF = """\
[fwupd]
DisabledDevices=2082b5e0-7a64-478a-b1b2-e3404fab6dad;aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee
DisabledPlugins=udev;test
EspLocation=/boot/efi
ArchiveSizeMax=512
UpdateMotd=false
OnlyTrusted=true

[uefi_capsule]
EnableGrubChainLoad=true
ScreenWidth=1920
OverrideESPMountPoint=/boot/efi
"""


def _install_fwupd_unit(tmp_path: Path) -> None:
    unit_dir = tmp_path / "usr" / "lib" / "systemd" / "system"
    unit_dir.mkdir(parents=True, exist_ok=True)
    (unit_dir / "fwupd.service").write_text(
        "[Unit]\nDescription=Firmware update daemon\n\n"
        "[Service]\nType=dbus\nBusName=org.freedesktop.fwupd\n",
        encoding="utf-8",
    )


def _write_fwupd_conf(tmp_path: Path, content: str) -> None:
    conf_dir = tmp_path / "etc" / "fwupd"
    conf_dir.mkdir(parents=True, exist_ok=True)
    (conf_dir / "fwupd.conf").write_text(content, encoding="utf-8")


def test_fwupd_scanner_discovered() -> None:
    scanners = ScannerLoader().discover()
    assert "services.fwupd" in scanners


def test_fwupd_scanner_empty(tmp_path: Path) -> None:
    assert fwupd.scan(SystemContext(tmp_path)) is None


def test_fwupd_scanner_config_without_unit_returns_none(tmp_path: Path) -> None:
    _write_fwupd_conf(tmp_path, CUSTOM_FWUPD_CONF)
    assert fwupd.scan(SystemContext(tmp_path)) is None


def test_fwupd_scanner_masked_unit_returns_none(tmp_path: Path) -> None:
    _install_fwupd_unit(tmp_path)
    etc_systemd = tmp_path / "etc" / "systemd" / "system"
    etc_systemd.mkdir(parents=True)
    (etc_systemd / "fwupd.service").symlink_to("/dev/null")
    _write_fwupd_conf(tmp_path, CUSTOM_FWUPD_CONF)

    assert fwupd.scan(SystemContext(tmp_path)) is None


def test_fwupd_scanner_stock_empty_config(tmp_path: Path) -> None:
    _install_fwupd_unit(tmp_path)
    _write_fwupd_conf(tmp_path, STOCK_FWUPD_CONF)

    mod = fwupd.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.daemonSettings == {}
    assert mod.uefiCapsuleSettings == {}
    assert mod.resolve_claims() == {"fwupd"}

    cfg = emit_config(mod, source="services.fwupd", prefix=mod.prefix)
    assert cfg.get(("services", "fwupd", "enable")).value is True
    assert cfg.get(("services", "fwupd", "daemonSettings")) is None
    assert cfg.get(("services", "fwupd", "uefiCapsuleSettings")) is None


def test_fwupd_scanner_unit_without_config(tmp_path: Path) -> None:
    _install_fwupd_unit(tmp_path)

    mod = fwupd.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.daemonSettings == {}
    assert mod.uefiCapsuleSettings == {}
    assert mod.resolve_claims() == {"fwupd"}


def test_fwupd_scanner_custom_config(tmp_path: Path) -> None:
    _install_fwupd_unit(tmp_path)
    _write_fwupd_conf(tmp_path, CUSTOM_FWUPD_CONF)

    mod = fwupd.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.daemonSettings == {
        "DisabledDevices": [
            "2082b5e0-7a64-478a-b1b2-e3404fab6dad",
            "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        ],
        "DisabledPlugins": ["udev", "test"],
        "EspLocation": "/boot/efi",
        "ArchiveSizeMax": 512,
        "UpdateMotd": False,
        "OnlyTrusted": True,
    }
    assert mod.uefiCapsuleSettings == {
        "EnableGrubChainLoad": True,
        "ScreenWidth": 1920,
        "OverrideESPMountPoint": "/boot/efi",
    }
    assert mod.resolve_claims() == {"fwupd"}

    cfg = emit_config(mod, source="services.fwupd", prefix=mod.prefix)
    assert cfg.get(("services", "fwupd", "enable")).value is True
    assert cfg.get(
        ("services", "fwupd", "daemonSettings", "DisabledPlugins")
    ).value == [
        "udev",
        "test",
    ]
    assert (
        cfg.get(("services", "fwupd", "uefiCapsuleSettings", "ScreenWidth")).value
        == 1920
    )


def test_fwupd_scanner_filters_invalid_and_internal_keys(tmp_path: Path) -> None:
    _install_fwupd_unit(tmp_path)
    _write_fwupd_conf(
        tmp_path,
        "[fwupd]\n"
        "DisabledDevices=;\n"
        "DisabledPlugins=\n"
        "EspLocation=relative/path\n"
        "TestDevices=true\n"
        "NumericZero=0\n"
        "UriValue=https://example.com:8443/fw\n",
    )

    mod = fwupd.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.daemonSettings == {
        "NumericZero": 0,
        "UriValue": "https://example.com:8443/fw",
    }


def test_fwupd_scanner_malformed_ini_returns_enabled_module(tmp_path: Path) -> None:
    _install_fwupd_unit(tmp_path)
    _write_fwupd_conf(tmp_path, "not valid ini without section header\n")

    mod = fwupd.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.daemonSettings == {}
    assert mod.uefiCapsuleSettings == {}


@pytest.mark.nix_eval
def test_fwupd_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _install_fwupd_unit(tmp_path)
    _write_fwupd_conf(tmp_path, CUSTOM_FWUPD_CONF)

    mod = fwupd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
