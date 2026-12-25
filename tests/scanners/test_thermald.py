from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.asset import Asset
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.services.thermald import thermald
from nix_scribe.tools.eval import NixEvalResult

CUSTOM_THERMAL_CONF = """\
<?xml version="1.0"?>
<ThermalConfiguration>
  <Platform>
    <Name>Custom Laptop</Name>
    <ProductName>*</ProductName>
    <Preference>QUIET</Preference>
  </Platform>
</ThermalConfiguration>
"""

DISTRO_CDEV_ORDER_XML = """\
<CoolingDeviceOrder>
  <CoolingDevice>rapl_controller</CoolingDevice>
  <CoolingDevice>intel_pstate</CoolingDevice>
</CoolingDeviceOrder>
"""

DISTRO_FEATURES_XML = """\
<ThermaldFeatures>
  <DbusControl> 0 </DbusControl>
  <XMLThermalConfig> 1 </XMLThermalConfig>
</ThermaldFeatures>
"""


def _enable_thermald(tmp_path: Path) -> None:
    unit_dir = tmp_path / "usr" / "lib" / "systemd" / "system"
    unit_dir.mkdir(parents=True, exist_ok=True)
    unit_file = unit_dir / "thermald.service"
    unit_file.write_text(
        "[Unit]\nDescription=Thermal Daemon Service\n[Service]\n"
        "ExecStart=/usr/bin/thermald --systemd --dbus-enable --adaptive\n",
        encoding="utf-8",
    )
    wants_dir = tmp_path / "etc" / "systemd" / "system" / "multi-user.target.wants"
    wants_dir.mkdir(parents=True, exist_ok=True)
    (wants_dir / "thermald.service").symlink_to(
        "/usr/lib/systemd/system/thermald.service"
    )


def _write_dropin(tmp_path: Path, filename: str, content: str) -> None:
    dropin_dir = tmp_path / "etc" / "systemd" / "system" / "thermald.service.d"
    dropin_dir.mkdir(parents=True, exist_ok=True)
    (dropin_dir / filename).write_text(content, encoding="utf-8")


def test_thermald_scanner_empty(tmp_path: Path) -> None:
    assert thermald.scan(SystemContext(tmp_path)) is None


def test_thermald_scanner_not_enabled_ignores_configs(tmp_path: Path) -> None:
    conf_dir = tmp_path / "etc" / "thermald"
    conf_dir.mkdir(parents=True)
    (conf_dir / "thermal-cpu-cdev-order.xml").write_text(
        DISTRO_CDEV_ORDER_XML, encoding="utf-8"
    )
    (conf_dir / "thermald-features.xml").write_text(
        DISTRO_FEATURES_XML, encoding="utf-8"
    )
    (conf_dir / "thermal-conf.xml").write_text(CUSTOM_THERMAL_CONF, encoding="utf-8")

    assert thermald.scan(SystemContext(tmp_path)) is None


def test_thermald_scanner_masked_returns_none(tmp_path: Path) -> None:
    _enable_thermald(tmp_path)
    mask_path = tmp_path / "etc" / "systemd" / "system" / "thermald.service"
    mask_path.symlink_to("/dev/null")

    assert thermald.scan(SystemContext(tmp_path)) is None


def test_thermald_scanner_enabled_default_distro_files(tmp_path: Path) -> None:
    _enable_thermald(tmp_path)
    conf_dir = tmp_path / "etc" / "thermald"
    conf_dir.mkdir(parents=True)
    (conf_dir / "thermal-cpu-cdev-order.xml").write_text(
        DISTRO_CDEV_ORDER_XML, encoding="utf-8"
    )
    (conf_dir / "thermald-features.xml").write_text(
        DISTRO_FEATURES_XML, encoding="utf-8"
    )

    mod = thermald.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.debug is None
    assert mod.ignoreCpuidCheck is None
    assert mod.configFile is None
    assert mod.resolve_claims() == {"thermald"}

    cfg = emit_config(mod, source="services.thermald", prefix=mod.prefix)
    assert cfg.get(("services", "thermald", "enable")).value is True
    assert cfg.get(("services", "thermald", "configFile")) is None


def test_thermald_scanner_with_custom_thermal_conf(tmp_path: Path) -> None:
    _enable_thermald(tmp_path)
    conf_dir = tmp_path / "etc" / "thermald"
    conf_dir.mkdir(parents=True)
    (conf_dir / "thermal-conf.xml").write_text(CUSTOM_THERMAL_CONF, encoding="utf-8")

    mod = thermald.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.configFile == Asset("thermald-thermal-conf.xml", CUSTOM_THERMAL_CONF)

    cfg = emit_config(mod, source="services.thermald", prefix=mod.prefix)
    assert cfg.get(("services", "thermald", "configFile")).value == mod.configFile


def test_thermald_scanner_skips_empty_thermal_conf(tmp_path: Path) -> None:
    _enable_thermald(tmp_path)
    conf_dir = tmp_path / "etc" / "thermald"
    conf_dir.mkdir(parents=True)
    (conf_dir / "thermal-conf.xml").write_text("   \n\t\n", encoding="utf-8")

    mod = thermald.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.configFile is None


def test_thermald_scanner_override_flags_and_custom_config(tmp_path: Path) -> None:
    _enable_thermald(tmp_path)
    conf_dir = tmp_path / "etc" / "thermald"
    conf_dir.mkdir(parents=True)
    (conf_dir / "custom.xml").write_text(CUSTOM_THERMAL_CONF, encoding="utf-8")

    _write_dropin(
        tmp_path,
        "override.conf",
        "[Service]\n"
        "ExecStart=\n"
        "ExecStart=/usr/sbin/thermald --systemd --dbus-enable "
        "--ignore-cpuid-check --loglevel=debug "
        "--config-file /etc/thermald/custom.xml\n",
    )

    mod = thermald.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.debug is True
    assert mod.ignoreCpuidCheck is True
    assert mod.configFile == Asset("thermald-custom.xml", CUSTOM_THERMAL_CONF)


def test_thermald_scanner_override_equals_and_space_flags(tmp_path: Path) -> None:
    _enable_thermald(tmp_path)
    conf_dir = tmp_path / "etc" / "thermald"
    conf_dir.mkdir(parents=True)
    (conf_dir / "alt.xml").write_text(CUSTOM_THERMAL_CONF, encoding="utf-8")

    _write_dropin(
        tmp_path,
        "10-flags.conf",
        "[Service]\n"
        "ExecStart=\n"
        "ExecStart=/usr/bin/thermald --systemd --loglevel debug "
        "--config-file=/etc/thermald/alt.xml\n",
    )

    mod = thermald.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.debug is True
    assert mod.ignoreCpuidCheck is None
    assert mod.configFile == Asset("thermald-alt.xml", CUSTOM_THERMAL_CONF)


def test_thermald_scanner_discovered() -> None:
    loader = ScannerLoader()
    scanners = loader.discover()
    assert "services.thermald" in scanners


@pytest.mark.nix_eval
def test_thermald_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _enable_thermald(tmp_path)
    mod = thermald.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok


@pytest.mark.nix_eval
def test_thermald_with_options_and_asset_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _enable_thermald(tmp_path)
    conf_dir = tmp_path / "etc" / "thermald"
    conf_dir.mkdir(parents=True)
    (conf_dir / "thermal-conf.xml").write_text(CUSTOM_THERMAL_CONF, encoding="utf-8")
    _write_dropin(
        tmp_path,
        "override.conf",
        "[Service]\n"
        "ExecStart=\n"
        "ExecStart=/usr/bin/thermald --systemd --dbus-enable "
        "--ignore-cpuid-check --loglevel=debug\n",
    )

    mod = thermald.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
