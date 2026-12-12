from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.services.tlp import tlp
from nix_scribe.tools.eval import NixEvalResult

DEFAULT_TLP_CONF = """\
# /etc/tlp.conf - TLP user configuration
#TLP_ENABLE=1
#CPU_SCALING_GOVERNOR_ON_AC=powersave
#START_CHARGE_THRESH_BAT0=75
"""

CUSTOM_TLP_CONF = """\
# /etc/tlp.conf
CPU_SCALING_GOVERNOR_ON_AC="performance"
CPU_SCALING_GOVERNOR_ON_BAT="powersave"
CPU_BOOST_ON_AC=1 # enable boost on AC
CPU_BOOST_ON_BAT=0
START_CHARGE_THRESH_BAT0=75
STOP_CHARGE_THRESH_BAT0=80
SATA_LINKPWR_ON_BAT="med_power_with_dipm"
DISK_APM_LEVEL_ON_AC="254 254"
RUNTIME_PM_DRIVER_DENYLIST=""
"""

TLP_D_README = """\
This directory is intended to contain drop-in customizations for TLP.
PARAMETER="ignored because README does not end with .conf"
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


def test_tlp_scanner_is_discovered() -> None:
    scanners = ScannerLoader().discover()
    assert "services.tlp" in scanners


def test_tlp_scanner_empty(tmp_path: Path) -> None:
    assert tlp.scan(SystemContext(tmp_path)) is None


def test_tlp_scanner_config_without_enabled_service_returns_none(
    tmp_path: Path,
) -> None:
    etc = tmp_path / "etc"
    etc.mkdir(parents=True, exist_ok=True)
    (etc / "tlp.conf").write_text(CUSTOM_TLP_CONF, encoding="utf-8")

    assert tlp.scan(SystemContext(tmp_path)) is None


def test_tlp_scanner_enabled_with_commented_defaults(tmp_path: Path) -> None:
    _enable_unit(tmp_path, "tlp.service", lib_dir="lib/systemd/system")
    etc = tmp_path / "etc"
    etc.mkdir(parents=True, exist_ok=True)
    (etc / "tlp.conf").write_text(DEFAULT_TLP_CONF, encoding="utf-8")
    tlp_d = etc / "tlp.d"
    tlp_d.mkdir()
    (tlp_d / "00-template.conf").write_text('# PARAMETER="value"\n', encoding="utf-8")
    (tlp_d / "README").write_text(TLP_D_README, encoding="utf-8")

    mod = tlp.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.pd_enable is None
    assert mod.settings == {}
    assert mod.resolve_claims() == {"tlp"}

    cfg = emit_config(mod, source="services.tlp", prefix=mod.prefix)
    assert cfg.get(("services", "tlp", "enable")).value is True
    assert cfg.get(("services", "tlp", "settings")) is None
    assert cfg.get(("services", "tlp", "pd", "enable")) is None


def test_tlp_scanner_reads_settings_and_precedence(tmp_path: Path) -> None:
    _enable_unit(tmp_path, "tlp.service")
    tlp_d = tmp_path / "etc/tlp.d"
    tlp_d.mkdir(parents=True)
    (tlp_d / "README").write_text(TLP_D_README, encoding="utf-8")
    (tlp_d / "10-base.conf").write_text(
        'START_CHARGE_THRESH_BAT0=60\nUSB_DENYLIST="1111:2222"\n',
        encoding="utf-8",
    )
    (tlp_d / "20-extra.conf").write_text(
        'USB_DENYLIST+="3333:4444"\nTLP_DEFAULT_MODE=BAT\n',
        encoding="utf-8",
    )
    (tmp_path / "etc/tlp.conf").write_text(
        CUSTOM_TLP_CONF + 'USB_DENYLIST+="5555:6666"\n',
        encoding="utf-8",
    )

    mod = tlp.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.resolve_claims() == {"tlp"}
    assert mod.settings == {
        "START_CHARGE_THRESH_BAT0": 75,
        "STOP_CHARGE_THRESH_BAT0": 80,
        "USB_DENYLIST": ["1111:2222", "3333:4444", "5555:6666"],
        "TLP_DEFAULT_MODE": "BAT",
        "CPU_SCALING_GOVERNOR_ON_AC": "performance",
        "CPU_SCALING_GOVERNOR_ON_BAT": "powersave",
        "CPU_BOOST_ON_AC": 1,
        "CPU_BOOST_ON_BAT": 0,
        "SATA_LINKPWR_ON_BAT": "med_power_with_dipm",
        "DISK_APM_LEVEL_ON_AC": ["254", "254"],
        "RUNTIME_PM_DRIVER_DENYLIST": "",
    }


def test_tlp_scanner_append_against_intrinsic_defaults(tmp_path: Path) -> None:
    _enable_unit(tmp_path, "tlp.service")
    defaults_dir = tmp_path / "usr/share/tlp"
    defaults_dir.mkdir(parents=True)
    (defaults_dir / "defaults.conf").write_text(
        'DISK_DEVICES="nvme0n1 sda"\n', encoding="utf-8"
    )
    etc = tmp_path / "etc"
    etc.mkdir(parents=True, exist_ok=True)
    (etc / "tlp.conf").write_text(
        'DISK_DEVICES+="sdb"\nPCI_SLOT="0001"\n', encoding="utf-8"
    )

    mod = tlp.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.settings == {
        "DISK_DEVICES": ["nvme0n1", "sda", "sdb"],
        "PCI_SLOT": "0001",
    }


def test_tlp_scanner_with_tlp_pd_enabled(tmp_path: Path) -> None:
    _enable_unit(tmp_path, "tlp.service")
    _enable_unit(tmp_path, "tlp-pd.service", target="graphical.target")

    mod = tlp.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.pd_enable is True
    assert mod.resolve_claims() == {"tlp", "tlp-pd"}

    cfg = emit_config(mod, source="services.tlp", prefix=mod.prefix)
    assert cfg.get(("services", "tlp", "enable")).value is True
    assert cfg.get(("services", "tlp", "pd", "enable")).value is True


@pytest.mark.nix_eval
def test_tlp_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _enable_unit(tmp_path, "tlp.service")
    _enable_unit(tmp_path, "tlp-pd.service", target="graphical.target")
    tlp_d = tmp_path / "etc/tlp.d"
    tlp_d.mkdir(parents=True)
    (tlp_d / "10-usb.conf").write_text('USB_DENYLIST="1111:2222"\n', encoding="utf-8")
    (tmp_path / "etc/tlp.conf").write_text(
        CUSTOM_TLP_CONF + 'USB_DENYLIST+="3333:4444"\n',
        encoding="utf-8",
    )

    mod = tlp.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
