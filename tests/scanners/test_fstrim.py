from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.export.defaults import DefaultsMode, filter_defaults
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.services.fstrim import fstrim
from nix_scribe.tools.eval import NixEvalResult

VENDOR_FSTRIM_TIMER = """\
[Unit]
Description=Discard unused filesystem blocks once a week
Documentation=man:fstrim

[Timer]
OnCalendar=weekly
AccuracySec=1h
Persistent=true
RandomizedDelaySec=100min

[Install]
WantedBy=timers.target
"""


def _write_unit(
    tmp_path: Path,
    unit_name: str,
    content: str | None = None,
    *,
    lib_dir: str = "usr/lib/systemd/system",
) -> None:
    unit_dir = tmp_path / lib_dir
    unit_dir.mkdir(parents=True, exist_ok=True)
    text = content if content is not None else f"[Unit]\nDescription={unit_name}\n"
    (unit_dir / unit_name).write_text(text, encoding="utf-8")


def _enable_unit(
    tmp_path: Path,
    unit_name: str,
    *,
    target: str = "timers.target",
    lib_dir: str = "usr/lib/systemd/system",
    content: str | None = None,
) -> None:
    _write_unit(tmp_path, unit_name, content=content, lib_dir=lib_dir)
    wants_dir = tmp_path / "etc/systemd/system" / f"{target}.wants"
    wants_dir.mkdir(parents=True, exist_ok=True)
    (wants_dir / unit_name).symlink_to(f"/{lib_dir}/{unit_name}")


def _mask_unit(tmp_path: Path, unit_name: str) -> None:
    target_dir = tmp_path / "etc/systemd/system"
    target_dir.mkdir(parents=True, exist_ok=True)
    (target_dir / unit_name).symlink_to("/dev/null")


def test_fstrim_scanner_is_discovered() -> None:
    scanners = ScannerLoader().discover()
    assert "services.fstrim" in scanners


def test_fstrim_empty_and_disabled(tmp_path: Path) -> None:
    assert fstrim.scan(SystemContext(tmp_path)) is None

    _write_unit(tmp_path, "fstrim.timer", content=VENDOR_FSTRIM_TIMER)
    assert fstrim.scan(SystemContext(tmp_path)) is None


def test_fstrim_masked_emits_enable_false(tmp_path: Path) -> None:
    _write_unit(tmp_path, "fstrim.timer", content=VENDOR_FSTRIM_TIMER)
    _mask_unit(tmp_path, "fstrim.timer")

    mod = fstrim.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is False
    assert mod.interval is None
    assert mod.resolve_claims() == set()

    cfg = emit_config(mod, source="services.fstrim", prefix=mod.prefix)
    assert cfg.get(("services", "fstrim", "enable")).value is False
    assert cfg.get(("services", "fstrim", "interval")) is None


def test_fstrim_enabled_with_default_weekly_interval(tmp_path: Path) -> None:
    _enable_unit(
        tmp_path,
        "fstrim.timer",
        content=VENDOR_FSTRIM_TIMER,
    )

    mod = fstrim.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.interval == "weekly"
    assert mod.resolve_claims() == set()

    cfg = emit_config(mod, source="services.fstrim", prefix=mod.prefix)
    filtered, matched = filter_defaults(cfg, mode=DefaultsMode.KEEP_ENABLE)
    assert filtered.get(("services", "fstrim", "enable")).value is True
    assert filtered.get(("services", "fstrim", "interval")) is None
    assert [record.path for record in matched] == [("services", "fstrim", "interval")]


def test_fstrim_dropin_reset_and_calendar_with_colons(tmp_path: Path) -> None:
    _enable_unit(
        tmp_path,
        "fstrim.timer",
        content=VENDOR_FSTRIM_TIMER,
    )
    dropin_dir = tmp_path / "etc/systemd/system/fstrim.timer.d"
    dropin_dir.mkdir(parents=True)
    (dropin_dir / "override.conf").write_text(
        "[Timer]\nOnCalendar=\nOnCalendar=Mon *-*-* 02:00:00\n",
        encoding="utf-8",
    )

    mod = fstrim.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.interval == "Mon *-*-* 02:00:00"

    cfg = emit_config(mod, source="services.fstrim", prefix=mod.prefix)
    assert cfg.get(("services", "fstrim", "interval")).value == "Mon *-*-* 02:00:00"


def test_fstrim_etc_unit_shadows_vendor_unit(tmp_path: Path) -> None:
    _enable_unit(
        tmp_path,
        "fstrim.timer",
        content=VENDOR_FSTRIM_TIMER,
    )
    _write_unit(
        tmp_path,
        "fstrim.timer",
        lib_dir="etc/systemd/system",
        content="[Timer]\nOnCalendar=daily\n",
    )

    mod = fstrim.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.interval == "daily"


def test_fstrim_dropin_clearing_oncalendar_omits_interval(tmp_path: Path) -> None:
    _enable_unit(
        tmp_path,
        "fstrim.timer",
        content=VENDOR_FSTRIM_TIMER,
    )
    dropin_dir = tmp_path / "etc/systemd/system/fstrim.timer.d"
    dropin_dir.mkdir(parents=True)
    (dropin_dir / "clear.conf").write_text("[Timer]\nOnCalendar=\n", encoding="utf-8")

    mod = fstrim.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.interval is None


@pytest.mark.nix_eval
def test_fstrim_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _enable_unit(
        tmp_path,
        "fstrim.timer",
        content=VENDOR_FSTRIM_TIMER,
    )
    dropin_dir = tmp_path / "etc/systemd/system/fstrim.timer.d"
    dropin_dir.mkdir(parents=True)
    (dropin_dir / "override.conf").write_text(
        "[Timer]\nOnCalendar=\nOnCalendar=daily\n",
        encoding="utf-8",
    )

    mod = fstrim.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok


@pytest.mark.nix_eval
def test_fstrim_disabled_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _write_unit(tmp_path, "fstrim.timer", content=VENDOR_FSTRIM_TIMER)
    _mask_unit(tmp_path, "fstrim.timer")

    mod = fstrim.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is False
    assert assert_nix_evaluates(mod).ok
