from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.services.auto_cpufreq import auto_cpufreq
from nix_scribe.tools.eval import NixEvalResult

CUSTOM_AUTO_CPUFREQ_CONF = """\
# settings for when connected to a power source
[charger]
governor = performance
energy_performance_preference = performance
scaling_min_freq = 800000
scaling_max_freq = 4200000
turbo = auto
enable_thresholds = true
start_threshold = 20
stop_threshold = 80

# settings for when using battery power
[battery]
governor = powersave
energy_performance_preference = power
turbo = never
battery_charging_limit = 80
"""

COMMENTED_AUTO_CPUFREQ_CONF = """\
# /etc/auto-cpufreq.conf
[charger]
# governor = performance

[battery]
# governor = powersave
"""


def _enable_unit(
    tmp_path: Path,
    unit_name: str,
    *,
    target: str = "multi-user.target",
    lib_dir: str = "usr/lib/systemd/system",
) -> None:
    systemd_dir = tmp_path / lib_dir
    systemd_dir.mkdir(parents=True, exist_ok=True)
    (systemd_dir / unit_name).write_text(
        f"[Unit]\nDescription={unit_name}\n", encoding="utf-8"
    )

    wants_dir = tmp_path / "etc/systemd/system" / f"{target}.wants"
    wants_dir.mkdir(parents=True, exist_ok=True)
    (wants_dir / unit_name).symlink_to(f"/{lib_dir}/{unit_name}")


def test_auto_cpufreq_scanner_is_discovered() -> None:
    scanners = ScannerLoader().discover()
    assert "services.auto-cpufreq" in scanners


def test_auto_cpufreq_scanner_empty(tmp_path: Path) -> None:
    assert auto_cpufreq.scan(SystemContext(tmp_path)) is None


def test_auto_cpufreq_scanner_config_without_enabled_service_returns_none(
    tmp_path: Path,
) -> None:
    etc = tmp_path / "etc"
    etc.mkdir(parents=True, exist_ok=True)
    (etc / "auto-cpufreq.conf").write_text(CUSTOM_AUTO_CPUFREQ_CONF, encoding="utf-8")

    assert auto_cpufreq.scan(SystemContext(tmp_path)) is None


def test_auto_cpufreq_scanner_enabled_without_config(tmp_path: Path) -> None:
    _enable_unit(tmp_path, "auto-cpufreq.service")

    mod = auto_cpufreq.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.settings == {}
    assert mod.resolve_claims() == {"auto-cpufreq"}

    cfg = emit_config(mod, source="services.auto-cpufreq", prefix=mod.prefix)
    assert cfg.get(("services", "auto-cpufreq", "enable")).value is True
    assert cfg.get(("services", "auto-cpufreq", "settings")) is None


def test_auto_cpufreq_scanner_enabled_with_commented_sections(tmp_path: Path) -> None:
    _enable_unit(tmp_path, "auto-cpufreq.service")
    etc = tmp_path / "etc"
    etc.mkdir(parents=True, exist_ok=True)
    (etc / "auto-cpufreq.conf").write_text(
        COMMENTED_AUTO_CPUFREQ_CONF, encoding="utf-8"
    )

    mod = auto_cpufreq.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.settings == {}

    cfg = emit_config(mod, source="services.auto-cpufreq", prefix=mod.prefix)
    assert cfg.get(("services", "auto-cpufreq", "enable")).value is True
    assert cfg.get(("services", "auto-cpufreq", "settings")) is None


def test_auto_cpufreq_scanner_reads_charger_and_battery_settings(
    tmp_path: Path,
) -> None:
    _enable_unit(tmp_path, "auto-cpufreq.service")
    etc = tmp_path / "etc"
    etc.mkdir(parents=True, exist_ok=True)
    (etc / "auto-cpufreq.conf").write_text(CUSTOM_AUTO_CPUFREQ_CONF, encoding="utf-8")

    mod = auto_cpufreq.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.resolve_claims() == {"auto-cpufreq"}
    assert mod.settings == {
        "charger": {
            "governor": "performance",
            "energy_performance_preference": "performance",
            "scaling_min_freq": 800000,
            "scaling_max_freq": 4200000,
            "turbo": "auto",
            "enable_thresholds": True,
            "start_threshold": 20,
            "stop_threshold": 80,
        },
        "battery": {
            "governor": "powersave",
            "energy_performance_preference": "power",
            "turbo": "never",
            "battery_charging_limit": 80,
        },
    }

    cfg = emit_config(mod, source="services.auto-cpufreq", prefix=mod.prefix)
    assert cfg.get(("services", "auto-cpufreq", "enable")).value is True
    assert (
        cfg.get(("services", "auto-cpufreq", "settings", "charger", "turbo")).value
        == "auto"
    )
    assert (
        cfg.get(
            ("services", "auto-cpufreq", "settings", "charger", "enable_thresholds")
        ).value
        is True
    )
    assert (
        cfg.get(
            (
                "services",
                "auto-cpufreq",
                "settings",
                "battery",
                "battery_charging_limit",
            )
        ).value
        == 80
    )


@pytest.mark.nix_eval
def test_auto_cpufreq_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _enable_unit(tmp_path, "auto-cpufreq.service")
    etc = tmp_path / "etc"
    etc.mkdir(parents=True, exist_ok=True)
    (etc / "auto-cpufreq.conf").write_text(CUSTOM_AUTO_CPUFREQ_CONF, encoding="utf-8")

    mod = auto_cpufreq.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
