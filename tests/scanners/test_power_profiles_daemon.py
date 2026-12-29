from collections.abc import Callable
from pathlib import Path

import pytest
from nix_scribe_tools.eval import NixEvalResult

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.services.power_profiles_daemon import power_profiles_daemon


def _write_unit(tmp_path: Path, unit_name: str) -> None:
    unit_dir = tmp_path / "usr/lib/systemd/system"
    unit_dir.mkdir(parents=True, exist_ok=True)
    (unit_dir / unit_name).write_text(
        f"[Unit]\nDescription={unit_name}\n", encoding="utf-8"
    )


def _enable_unit(
    tmp_path: Path,
    unit_name: str,
    *,
    target: str = "multi-user.target",
) -> None:
    _write_unit(tmp_path, unit_name)
    wants_dir = tmp_path / "etc/systemd/system" / f"{target}.wants"
    wants_dir.mkdir(parents=True, exist_ok=True)
    (wants_dir / unit_name).symlink_to(f"/usr/lib/systemd/system/{unit_name}")


def _mask_unit(tmp_path: Path, unit_name: str) -> None:
    target_dir = tmp_path / "etc/systemd/system"
    target_dir.mkdir(parents=True, exist_ok=True)
    (target_dir / unit_name).symlink_to("/dev/null")


def test_power_profiles_daemon_scanner_is_discovered() -> None:
    scanners = ScannerLoader().discover()
    assert "services.power-profiles-daemon" in scanners


def test_power_profiles_daemon_empty_and_static_unit(tmp_path: Path) -> None:
    assert power_profiles_daemon.scan(SystemContext(tmp_path)) is None

    _write_unit(tmp_path, "power-profiles-daemon.service")
    mod = power_profiles_daemon.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.resolve_claims() == {"power-profiles-daemon"}

    cfg = emit_config(mod, source="services.power-profiles-daemon", prefix=mod.prefix)
    assert cfg.get(("services", "power-profiles-daemon", "enable")).value is True


def test_power_profiles_daemon_enabled_and_masked(tmp_path: Path) -> None:
    _enable_unit(
        tmp_path,
        "power-profiles-daemon.service",
        target="graphical.target",
    )
    assert power_profiles_daemon.scan(SystemContext(tmp_path)) is not None

    _mask_unit(tmp_path, "power-profiles-daemon.service")
    assert power_profiles_daemon.scan(SystemContext(tmp_path)) is None


@pytest.mark.parametrize(
    "conflicting_unit",
    ["tlp.service", "tlp-pd.service", "auto-cpufreq.service"],
)
def test_power_profiles_daemon_disables_when_conflicting_service_enabled(
    tmp_path: Path,
    conflicting_unit: str,
) -> None:
    _write_unit(tmp_path, "power-profiles-daemon.service")
    _enable_unit(tmp_path, conflicting_unit)

    mod = power_profiles_daemon.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is False
    assert mod.resolve_claims() == set()


def test_power_profiles_daemon_disables_without_unit_when_tlp_enabled(
    tmp_path: Path,
) -> None:
    _enable_unit(tmp_path, "tlp.service")

    mod = power_profiles_daemon.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is False
    assert mod.resolve_claims() == set()


def test_power_profiles_daemon_ignores_disabled_tlp_unit(tmp_path: Path) -> None:
    _write_unit(tmp_path, "power-profiles-daemon.service")
    _write_unit(tmp_path, "tlp.service")

    mod = power_profiles_daemon.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True


@pytest.mark.nix_eval
def test_power_profiles_daemon_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _write_unit(tmp_path, "power-profiles-daemon.service")

    mod = power_profiles_daemon.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
