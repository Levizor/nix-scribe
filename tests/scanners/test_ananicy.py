from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.services.ananicy import ananicy
from nix_scribe.tools.eval import NixEvalResult

MOCK_ANANICY_CONF = """\
# /etc/ananicy.d/ananicy.conf
check_freq = 10 # seconds
apply_nice = true
apply_latnice = true
apply_ioclass = false
cgroup_realtime_workaround = true
log_applied_rule = false
loglevel = debug
"""


def _enable_unit(root: Path, unit: str) -> None:
    unit_dir = root / "usr" / "lib" / "systemd" / "system"
    unit_dir.mkdir(parents=True, exist_ok=True)
    (unit_dir / unit).write_text("[Unit]\nDescription=Ananicy\n", encoding="utf-8")

    wants_dir = root / "etc" / "systemd" / "system" / "multi-user.target.wants"
    wants_dir.mkdir(parents=True, exist_ok=True)
    (wants_dir / unit).symlink_to(f"/usr/lib/systemd/system/{unit}")


def _write_conf(root: Path, content: str) -> None:
    conf_dir = root / "etc" / "ananicy.d"
    conf_dir.mkdir(parents=True, exist_ok=True)
    (conf_dir / "ananicy.conf").write_text(content, encoding="utf-8")


def test_ananicy_scanner_discovered() -> None:
    scanners = ScannerLoader().discover()
    assert "services.ananicy" in scanners


def test_ananicy_scanner_empty(tmp_path: Path) -> None:
    context = SystemContext(tmp_path)
    assert ananicy.scan(context) is None


def test_ananicy_scanner_config_without_enabled_unit(tmp_path: Path) -> None:
    _write_conf(tmp_path, MOCK_ANANICY_CONF)
    assert ananicy.scan(SystemContext(tmp_path)) is None


def test_ananicy_scanner_legacy_enabled(tmp_path: Path) -> None:
    _enable_unit(tmp_path, "ananicy.service")
    _write_conf(
        tmp_path,
        "check_freq = 15\ncheck_disks_schedulers = false\napply_nice = true\n",
    )

    mod = ananicy.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.package is not None
    assert mod.rulesProvider is not None
    assert mod.settings == {
        "check_freq": 15,
        "check_disks_schedulers": False,
        "apply_nice": True,
    }
    assert mod.resolve_claims() == {"ananicy-cpp", "ananicy-rules-cachyos"}

    cfg = emit_config(mod, source="services.ananicy", prefix=mod.prefix)
    assert cfg.get(("services", "ananicy", "enable")).value is True
    assert cfg.get(("services", "ananicy", "settings", "check_freq")).value == 15


def test_ananicy_scanner_cpp_enabled(tmp_path: Path) -> None:
    _enable_unit(tmp_path, "ananicy-cpp.service")
    _write_conf(tmp_path, MOCK_ANANICY_CONF)

    mod = ananicy.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.package is not None
    assert mod.rulesProvider is not None
    assert mod.settings == {
        "check_freq": 10,
        "apply_nice": True,
        "apply_latnice": True,
        "apply_ioclass": False,
        "cgroup_realtime_workaround": True,
        "log_applied_rule": False,
        "loglevel": "debug",
    }
    assert mod.resolve_claims() == {"ananicy-cpp", "ananicy-rules-cachyos"}

    cfg = emit_config(mod, source="services.ananicy", prefix=mod.prefix)
    assert cfg.get(("services", "ananicy", "enable")).value is True
    assert cfg.get(("services", "ananicy", "settings", "loglevel")).value == "debug"


def test_ananicy_scanner_invalid_types_fallback_to_str(tmp_path: Path) -> None:
    _enable_unit(tmp_path, "ananicy-cpp.service")
    _write_conf(tmp_path, "check_freq = fast\napply_nice = maybe\nempty =\n")

    mod = ananicy.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.settings == {
        "check_freq": "fast",
        "apply_nice": "maybe",
    }


@pytest.mark.nix_eval
def test_ananicy_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _enable_unit(tmp_path, "ananicy-cpp.service")
    _write_conf(tmp_path, MOCK_ANANICY_CONF)

    mod = ananicy.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
