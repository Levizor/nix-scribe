from collections.abc import Callable
from pathlib import Path

import pytest
from nix_scribe_tools.eval import NixEvalResult

from nix_scribe.export.defaults import DefaultsMode, filter_defaults
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.scanners.services.upower import upower

STOCK_FEDORA_UPOWER_CONF = """\
# Only the system vendor should modify this file, ordinary users
# should not have to change anything.

[UPower]
EnableWattsUpPro=false
NoPollBatteries=false
IgnoreLid=false
UsePercentageForPolicy=true
PercentageLow=20.0
PercentageCritical=5.0
PercentageAction=2.0
TimeLow=1200
TimeCritical=300
TimeAction=120
AllowRiskyCriticalPowerAction=false
CriticalPowerAction=HybridSleep
"""

CUSTOM_UPOWER_CONF = """\
[UPower]
EnableWattsUpPro=true
NoPollBatteries=true
IgnoreLid=true
UsePercentageForPolicy=false
PercentageLow=15.0
PercentageCritical=10.0
PercentageAction=5.0
TimeLow=1800
TimeCritical=600
TimeAction=180
CriticalPowerAction=PowerOff
"""


def _install_upower_unit(tmp_path: Path) -> None:
    unit_dir = tmp_path / "usr" / "lib" / "systemd" / "system"
    unit_dir.mkdir(parents=True, exist_ok=True)
    (unit_dir / "upower.service").write_text(
        "[Unit]\nDescription=Daemon for power management\n\n"
        "[Service]\nType=dbus\nBusName=org.freedesktop.UPower\n",
        encoding="utf-8",
    )


def test_upower_scanner_empty(tmp_path: Path) -> None:
    assert upower.scan(SystemContext(tmp_path)) is None


def test_upower_scanner_config_without_unit_returns_none(tmp_path: Path) -> None:
    conf_dir = tmp_path / "etc" / "UPower"
    conf_dir.mkdir(parents=True)
    (conf_dir / "UPower.conf").write_text(CUSTOM_UPOWER_CONF, encoding="utf-8")

    assert upower.scan(SystemContext(tmp_path)) is None


def test_upower_scanner_masked_unit_returns_none(tmp_path: Path) -> None:
    _install_upower_unit(tmp_path)
    etc_systemd = tmp_path / "etc" / "systemd" / "system"
    etc_systemd.mkdir(parents=True)
    (etc_systemd / "upower.service").symlink_to("/dev/null")

    conf_dir = tmp_path / "etc" / "UPower"
    conf_dir.mkdir(parents=True)
    (conf_dir / "UPower.conf").write_text(CUSTOM_UPOWER_CONF, encoding="utf-8")

    assert upower.scan(SystemContext(tmp_path)) is None


def test_upower_scanner_stock_defaults_omitted(tmp_path: Path) -> None:
    _install_upower_unit(tmp_path)
    conf_dir = tmp_path / "etc" / "UPower"
    dropin_dir = conf_dir / "UPower.conf.d"
    dropin_dir.mkdir(parents=True)
    (conf_dir / "UPower.conf").write_text(STOCK_FEDORA_UPOWER_CONF, encoding="utf-8")
    (dropin_dir / "README.md").write_text(
        "# UPower Configuration Override\nNot an INI file.\n",
        encoding="utf-8",
    )

    mod = upower.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.enableWattsUpPro is False
    assert mod.noPollBatteries is False
    assert mod.ignoreLid is False
    assert mod.usePercentageForPolicy is True
    assert mod.percentageLow == 20
    assert mod.percentageCritical == 5
    assert mod.percentageAction == 2
    assert mod.timeLow == 1200
    assert mod.timeCritical == 300
    assert mod.timeAction == 120
    assert mod.allowRiskyCriticalPowerAction is False
    assert mod.criticalPowerAction == "HybridSleep"
    assert mod.resolve_claims() == {"upower"}

    cfg = emit_config(mod, source="services.upower", prefix=mod.prefix)
    filtered, _ = filter_defaults(cfg, mode=DefaultsMode.KEEP_ENABLE)
    assert filtered.get(("services", "upower", "enable")).value is True
    assert filtered.get(("services", "upower", "percentageLow")) is None
    assert filtered.get(("services", "upower", "criticalPowerAction")) is None


def test_upower_scanner_custom_config(tmp_path: Path) -> None:
    _install_upower_unit(tmp_path)
    conf_dir = tmp_path / "etc" / "UPower"
    conf_dir.mkdir(parents=True)
    (conf_dir / "UPower.conf").write_text(CUSTOM_UPOWER_CONF, encoding="utf-8")

    mod = upower.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.enableWattsUpPro is True
    assert mod.noPollBatteries is True
    assert mod.ignoreLid is True
    assert mod.usePercentageForPolicy is False
    assert mod.percentageLow == 15
    assert mod.percentageCritical == 10
    assert mod.percentageAction == 5
    assert mod.timeLow == 1800
    assert mod.timeCritical == 600
    assert mod.timeAction == 180
    assert mod.allowRiskyCriticalPowerAction is None
    assert mod.criticalPowerAction == "PowerOff"
    assert mod.resolve_claims() == {"upower"}

    cfg = emit_config(mod, source="services.upower", prefix=mod.prefix)
    assert cfg.get(("services", "upower", "enable")).value is True
    assert cfg.get(("services", "upower", "ignoreLid")).value is True
    assert cfg.get(("services", "upower", "percentageLow")).value == 15
    assert cfg.get(("services", "upower", "criticalPowerAction")).value == "PowerOff"


def test_upower_scanner_dropin_precedence_and_rounding(tmp_path: Path) -> None:
    _install_upower_unit(tmp_path)
    conf_dir = tmp_path / "etc" / "UPower"
    dropin_dir = conf_dir / "UPower.conf.d"
    dropin_dir.mkdir(parents=True)

    (conf_dir / "UPower.conf").write_text(STOCK_FEDORA_UPOWER_CONF, encoding="utf-8")
    (dropin_dir / "README.md").write_text("# Docs\n", encoding="utf-8")
    (dropin_dir / "70-percentages.conf").write_text(
        "[UPower]\nPercentageLow=15.0\nPercentageCritical=10.0\nPercentageAction=5.0\n",
        encoding="utf-8",
    )
    (dropin_dir / "99-local.conf").write_text(
        "[UPower]\nPercentageAction=7.5\nPercentageLow=20.0\n",
        encoding="utf-8",
    )
    (dropin_dir / "99-ignored.bak").write_text(
        "[UPower]\nIgnoreLid=true\n",
        encoding="utf-8",
    )

    mod = upower.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.percentageLow == 20
    assert mod.percentageCritical == 10
    assert mod.percentageAction == 8
    assert mod.ignoreLid is False


def test_upower_scanner_risky_critical_action_allowed(tmp_path: Path) -> None:
    _install_upower_unit(tmp_path)
    conf_dir = tmp_path / "etc" / "UPower"
    conf_dir.mkdir(parents=True)
    (conf_dir / "UPower.conf").write_text(
        "[UPower]\nAllowRiskyCriticalPowerAction=true\nCriticalPowerAction=Suspend\n",
        encoding="utf-8",
    )

    mod = upower.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.allowRiskyCriticalPowerAction is True
    assert mod.criticalPowerAction == "Suspend"


def test_upower_scanner_risky_critical_action_without_flag_skipped(
    tmp_path: Path,
) -> None:
    _install_upower_unit(tmp_path)
    conf_dir = tmp_path / "etc" / "UPower"
    conf_dir.mkdir(parents=True)
    (conf_dir / "UPower.conf").write_text(
        "[UPower]\nAllowRiskyCriticalPowerAction=false\nCriticalPowerAction=Ignore\n",
        encoding="utf-8",
    )

    mod = upower.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.allowRiskyCriticalPowerAction is False
    assert mod.criticalPowerAction is None


def test_upower_scanner_invalid_values_and_malformed_ini(tmp_path: Path) -> None:
    _install_upower_unit(tmp_path)
    conf_dir = tmp_path / "etc" / "UPower"
    conf_dir.mkdir(parents=True)
    (conf_dir / "UPower.conf").write_text(
        "[UPower]\n"
        "IgnoreLid=maybe\n"
        "PercentageLow=-5\n"
        "PercentageCritical=true\n"
        "TimeLow=abc\n"
        "CriticalPowerAction=Shutdown\n",
        encoding="utf-8",
    )

    mod = upower.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.ignoreLid is None
    assert mod.percentageLow is None
    assert mod.percentageCritical is None
    assert mod.timeLow is None
    assert mod.criticalPowerAction is None

    (conf_dir / "UPower.conf").write_text("IgnoreLid=true\n", encoding="utf-8")
    mod_malformed = upower.scan(SystemContext(tmp_path))
    assert mod_malformed is not None
    assert mod_malformed.enable is True
    assert mod_malformed.ignoreLid is None


@pytest.mark.nix_eval
def test_upower_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _install_upower_unit(tmp_path)
    conf_dir = tmp_path / "etc" / "UPower"
    dropin_dir = conf_dir / "UPower.conf.d"
    dropin_dir.mkdir(parents=True)

    (conf_dir / "UPower.conf").write_text(CUSTOM_UPOWER_CONF, encoding="utf-8")
    (dropin_dir / "90-risky.conf").write_text(
        "[UPower]\nAllowRiskyCriticalPowerAction=true\nCriticalPowerAction=Suspend\n",
        encoding="utf-8",
    )

    mod = upower.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
