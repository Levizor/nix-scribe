from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.time.time import time
from nix_scribe.tools.eval import NixEvalResult

ADJTIME_LOCAL = """\
0.000000 1700000000 0.000000
1700000000
LOCAL
"""

ADJTIME_UTC = """\
0.000000 1700000000 0.000000
1700000000
UTC
"""


def test_time_scanner_is_discovered() -> None:
    scanners = ScannerLoader().discover()
    assert "time" in scanners


def test_time_scanner_empty(tmp_path: Path) -> None:
    context = SystemContext(tmp_path)
    assert time.scan(context) is None


def test_time_scanner_relative_localtime_symlink(tmp_path: Path) -> None:
    etc = tmp_path / "etc"
    etc.mkdir(parents=True)
    (etc / "localtime").symlink_to("../usr/share/zoneinfo/Europe/Berlin")

    mod = time.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.timeZone == "Europe/Berlin"
    assert mod.hardwareClockInLocalTime is None
    assert mod.resolve_claims() == {"tzdata"}

    cfg = emit_config(mod, source="time", prefix=mod.prefix)
    assert cfg.get(("time", "timeZone")).value == "Europe/Berlin"
    assert cfg.get(("time", "hardwareClockInLocalTime")) is None


def test_time_scanner_absolute_localtime_symlink(tmp_path: Path) -> None:
    etc = tmp_path / "etc"
    etc.mkdir(parents=True)
    (etc / "localtime").symlink_to("/usr/share/zoneinfo/America/Argentina/Buenos_Aires")

    mod = time.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.timeZone == "America/Argentina/Buenos_Aires"
    assert mod.hardwareClockInLocalTime is None


def test_time_scanner_nixos_etc_zoneinfo_symlink(tmp_path: Path) -> None:
    etc = tmp_path / "etc"
    etc.mkdir(parents=True)
    (etc / "localtime").symlink_to("/etc/zoneinfo/Europe/Warsaw")

    mod = time.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.timeZone == "Europe/Warsaw"


def test_time_scanner_chained_localtime_symlink(tmp_path: Path) -> None:
    etc = tmp_path / "etc"
    run = tmp_path / "run"
    etc.mkdir(parents=True)
    run.mkdir(parents=True)
    (run / "localtime").symlink_to("/usr/share/zoneinfo/Asia/Tokyo")
    (etc / "localtime").symlink_to("/run/localtime")

    mod = time.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.timeZone == "Asia/Tokyo"


def test_time_scanner_posix_zoneinfo_symlink(tmp_path: Path) -> None:
    etc = tmp_path / "etc"
    etc.mkdir(parents=True)
    (etc / "localtime").symlink_to("/usr/share/zoneinfo/posix/America/New_York")

    mod = time.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.timeZone == "America/New_York"


def test_time_scanner_localtime_takes_precedence_over_etc_timezone(
    tmp_path: Path,
) -> None:
    etc = tmp_path / "etc"
    etc.mkdir(parents=True)
    (etc / "localtime").symlink_to("../usr/share/zoneinfo/Europe/Berlin")
    (etc / "timezone").write_text("Etc/UTC\n", encoding="utf-8")

    mod = time.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.timeZone == "Europe/Berlin"


def test_time_scanner_etc_timezone_fallback_when_localtime_is_regular_file(
    tmp_path: Path,
) -> None:
    etc = tmp_path / "etc"
    etc.mkdir(parents=True)
    (etc / "localtime").write_bytes(b"TZif2\x00\x00\x00")
    (etc / "timezone").write_text("Europe/Paris\n", encoding="utf-8")

    mod = time.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.timeZone == "Europe/Paris"


def test_time_scanner_symlink_loop_falls_back_to_etc_timezone(tmp_path: Path) -> None:
    etc = tmp_path / "etc"
    etc.mkdir(parents=True)
    (etc / "localtime").symlink_to("/etc/localtime")
    (etc / "timezone").write_text("UTC\n", encoding="utf-8")

    mod = time.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.timeZone == "UTC"


def test_time_scanner_adjtime_utc_only_returns_none(tmp_path: Path) -> None:
    etc = tmp_path / "etc"
    etc.mkdir(parents=True)
    (etc / "adjtime").write_text(ADJTIME_UTC, encoding="utf-8")

    assert time.scan(SystemContext(tmp_path)) is None


def test_time_scanner_adjtime_utc_not_emitted_with_timezone(tmp_path: Path) -> None:
    etc = tmp_path / "etc"
    etc.mkdir(parents=True)
    (etc / "localtime").symlink_to("../usr/share/zoneinfo/Europe/London")
    (etc / "adjtime").write_text(ADJTIME_UTC, encoding="utf-8")

    mod = time.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.timeZone == "Europe/London"
    assert mod.hardwareClockInLocalTime is None


def test_time_scanner_adjtime_local_only(tmp_path: Path) -> None:
    etc = tmp_path / "etc"
    etc.mkdir(parents=True)
    (etc / "adjtime").write_text(ADJTIME_LOCAL, encoding="utf-8")

    mod = time.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.timeZone is None
    assert mod.hardwareClockInLocalTime is True

    cfg = emit_config(mod, source="time", prefix=mod.prefix)
    assert cfg.get(("time", "timeZone")) is None
    assert cfg.get(("time", "hardwareClockInLocalTime")).value is True


def test_time_scanner_timezone_and_local_hwclock(tmp_path: Path) -> None:
    etc = tmp_path / "etc"
    etc.mkdir(parents=True)
    (etc / "localtime").symlink_to("../usr/share/zoneinfo/America/New_York")
    (etc / "adjtime").write_text(ADJTIME_LOCAL, encoding="utf-8")

    mod = time.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.timeZone == "America/New_York"
    assert mod.hardwareClockInLocalTime is True

    cfg = emit_config(mod, source="time", prefix=mod.prefix)
    assert cfg.get(("time", "timeZone")).value == "America/New_York"
    assert cfg.get(("time", "hardwareClockInLocalTime")).value is True


@pytest.mark.nix_eval
def test_time_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    etc = tmp_path / "etc"
    etc.mkdir(parents=True)
    (etc / "localtime").symlink_to("../usr/share/zoneinfo/Europe/Berlin")
    (etc / "adjtime").write_text(ADJTIME_LOCAL, encoding="utf-8")

    mod = time.scan(SystemContext(tmp_path))
    assert mod is not None
    result = assert_nix_evaluates(mod)
    assert result.ok, result.error
