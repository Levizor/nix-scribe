from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.services.colord import colord
from nix_scribe.tools.eval import NixEvalResult

UNIT_CONTENT = """\
[Unit]
Description=Manage, Install and Generate Color Profiles

[Service]
Type=dbus
BusName=org.freedesktop.ColorManager
ExecStart=/usr/libexec/colord
User=colord
"""


def _install_colord_unit(root: Path, base: str = "usr/lib/systemd/system") -> Path:
    unit_dir = root / base
    unit_dir.mkdir(parents=True, exist_ok=True)
    unit_path = unit_dir / "colord.service"
    unit_path.write_text(UNIT_CONTENT, encoding="utf-8")
    return unit_path


def test_colord_scanner_empty(tmp_path: Path) -> None:
    assert colord.scan(SystemContext(tmp_path)) is None


def test_colord_scanner_unit_present(tmp_path: Path) -> None:
    _install_colord_unit(tmp_path)

    mod = colord.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.resolve_claims() == {"colord"}

    cfg = emit_config(mod, source="services.colord", prefix=mod.prefix)
    assert cfg.get(("services", "colord", "enable")).value is True


def test_colord_scanner_lib_systemd_unit(tmp_path: Path) -> None:
    _install_colord_unit(tmp_path, base="lib/systemd/system")

    mod = colord.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True


def test_colord_scanner_masked_unit(tmp_path: Path) -> None:
    _install_colord_unit(tmp_path)
    etc_systemd = tmp_path / "etc" / "systemd" / "system"
    etc_systemd.mkdir(parents=True)
    (etc_systemd / "colord.service").symlink_to("/dev/null")

    assert colord.scan(SystemContext(tmp_path)) is None


def test_colord_scanner_discovered_by_loader() -> None:
    scanners = ScannerLoader().discover()
    assert "services.colord" in scanners


@pytest.mark.nix_eval
def test_colord_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _install_colord_unit(tmp_path)

    mod = colord.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
