from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.services.pcscd import pcscd
from nix_scribe.tools.eval import NixEvalResult

DEFAULT_PCSCD_ENV = """\
# Defaults for pcscd (/etc/default/pcscd)
PCSCD_ARGS="--debug --apdu"
PCSCLITE_HP_DROPDIR="/usr/lib/pcsc/drivers/"
PCSCLITE_FILTER_IGNORE_READER_NAMES="Nitrokey:YubiKey"
PCSCLITE_FILTER_EXTEND_READER_NAMES=" $HOSTNAME"
"""

SERIAL_READER_CONF = """\
FRIENDLYNAME      "Some serial reader"
DEVICENAME        /dev/ttyS0
LIBPATH           /path/to/serial_reader.so
CHANNELID         1
"""


def _enable_unit(
    tmp_path: Path, unit: str, target: str = "sockets.target.wants"
) -> None:
    unit_dir = tmp_path / "usr/lib/systemd/system"
    unit_dir.mkdir(parents=True, exist_ok=True)
    unit_file = unit_dir / unit
    unit_file.write_text("[Unit]\nDescription=PC/SC Smart Card Daemon\n")

    wants_dir = tmp_path / "etc/systemd/system" / target
    wants_dir.mkdir(parents=True, exist_ok=True)
    (wants_dir / unit).symlink_to(f"/usr/lib/systemd/system/{unit}")


def test_pcscd_discovered_by_loader() -> None:
    scanners = ScannerLoader().discover()
    assert "services.pcscd" in scanners


def test_pcscd_empty_returns_none(tmp_path: Path) -> None:
    assert pcscd.scan(SystemContext(tmp_path)) is None


def test_pcscd_config_without_enabled_unit_returns_none(tmp_path: Path) -> None:
    default_dir = tmp_path / "etc/default"
    default_dir.mkdir(parents=True)
    (default_dir / "pcscd").write_text(DEFAULT_PCSCD_ENV, encoding="utf-8")

    assert pcscd.scan(SystemContext(tmp_path)) is None


def test_pcscd_socket_enabled_minimal(tmp_path: Path) -> None:
    _enable_unit(tmp_path, "pcscd.socket", "sockets.target.wants")

    mod = pcscd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.extraArgs == []
    assert mod.ignoreReaderNames == []
    assert mod.extendReaderNames is None
    assert mod.readerConfigs == []
    assert mod.resolve_claims() == {"pcsclite"}


def test_pcscd_service_enabled_with_full_config(tmp_path: Path) -> None:
    _enable_unit(tmp_path, "pcscd.service", "multi-user.target.wants")

    default_dir = tmp_path / "etc/default"
    default_dir.mkdir(parents=True)
    (default_dir / "pcscd").write_text(DEFAULT_PCSCD_ENV, encoding="utf-8")

    reader_dir = tmp_path / "etc/reader.conf.d"
    reader_dir.mkdir(parents=True)
    (reader_dir / "0comments").write_text("# comment only\n\n", encoding="utf-8")
    (reader_dir / ".hidden").write_text(SERIAL_READER_CONF, encoding="utf-8")
    (reader_dir / "backup.conf~").write_text(SERIAL_READER_CONF, encoding="utf-8")
    (reader_dir / "10-serial.conf").write_text(SERIAL_READER_CONF, encoding="utf-8")

    mod = pcscd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.extraArgs == ["--debug", "--apdu"]
    assert mod.ignoreReaderNames == ["Nitrokey", "YubiKey"]
    assert mod.extendReaderNames == " $HOSTNAME"
    assert mod.readerConfigs == [SERIAL_READER_CONF.strip()]
    assert mod.resolve_claims() == {"pcsclite"}

    cfg = emit_config(mod, source="services.pcscd", prefix=mod.prefix)
    assert cfg.get(("services", "pcscd", "enable")).value is True
    assert cfg.get(("services", "pcscd", "extraArgs")).value == ["--debug", "--apdu"]
    assert cfg.get(("services", "pcscd", "ignoreReaderNames")).value == [
        "Nitrokey",
        "YubiKey",
    ]
    assert cfg.get(("services", "pcscd", "extendReaderNames")).value == " $HOSTNAME"
    assert cfg.get(("services", "pcscd", "readerConfigs")).value == [
        SERIAL_READER_CONF.strip()
    ]


def test_pcscd_ignores_empty_and_stock_defaults(tmp_path: Path) -> None:
    _enable_unit(tmp_path, "pcscd.socket", "sockets.target.wants")

    default_dir = tmp_path / "etc/default"
    default_dir.mkdir(parents=True)
    (default_dir / "pcscd").write_text(
        'PCSCD_ARGS=""\n#PCSCLITE_FILTER_IGNORE_READER_NAMES="Contactless"\n',
        encoding="utf-8",
    )

    mod = pcscd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.extraArgs == []
    assert mod.ignoreReaderNames == []
    assert mod.extendReaderNames is None


def test_pcscd_reads_etc_reader_conf_and_handles_bad_args(tmp_path: Path) -> None:
    _enable_unit(tmp_path, "pcscd.socket", "sockets.target.wants")

    default_dir = tmp_path / "etc/default"
    default_dir.mkdir(parents=True)
    (default_dir / "pcscd").write_text('PCSCD_ARGS="--unterminated', encoding="utf-8")

    (tmp_path / "etc/reader.conf").write_text(SERIAL_READER_CONF, encoding="utf-8")

    mod = pcscd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.extraArgs == []
    assert mod.readerConfigs == [SERIAL_READER_CONF.strip()]


@pytest.mark.nix_eval
def test_pcscd_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _enable_unit(tmp_path, "pcscd.socket", "sockets.target.wants")

    default_dir = tmp_path / "etc/default"
    default_dir.mkdir(parents=True)
    (default_dir / "pcscd").write_text(DEFAULT_PCSCD_ENV, encoding="utf-8")

    reader_dir = tmp_path / "etc/reader.conf.d"
    reader_dir.mkdir(parents=True)
    (reader_dir / "10-serial.conf").write_text(SERIAL_READER_CONF, encoding="utf-8")

    mod = pcscd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
