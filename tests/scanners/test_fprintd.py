from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.services.fprintd import fprintd
from nix_scribe.tools.eval import NixEvalResult


def _write_unit(tmp_path: Path, unit_name: str) -> None:
    unit_dir = tmp_path / "usr/lib/systemd/system"
    unit_dir.mkdir(parents=True, exist_ok=True)
    (unit_dir / unit_name).write_text(
        f"[Unit]\nDescription={unit_name}\n", encoding="utf-8"
    )


def _mask_unit(tmp_path: Path, unit_name: str) -> None:
    target_dir = tmp_path / "etc/systemd/system"
    target_dir.mkdir(parents=True, exist_ok=True)
    (target_dir / unit_name).symlink_to("/dev/null")


def test_fprintd_scanner_is_discovered() -> None:
    scanners = ScannerLoader().discover()
    assert "services.fprintd" in scanners


def test_fprintd_empty_and_static_unit(tmp_path: Path) -> None:
    assert fprintd.scan(SystemContext(tmp_path)) is None

    _write_unit(tmp_path, "fprintd.service")
    mod = fprintd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.resolve_claims() == {"fprintd"}

    cfg = emit_config(mod, source="services.fprintd", prefix=mod.prefix)
    assert cfg.get(("services", "fprintd", "enable")).value is True


def test_fprintd_ignores_config_without_unit(tmp_path: Path) -> None:
    etc_dir = tmp_path / "etc"
    etc_dir.mkdir(parents=True, exist_ok=True)
    (etc_dir / "fprintd.conf").write_text("[storage]\ntype=file\n", encoding="utf-8")

    assert fprintd.scan(SystemContext(tmp_path)) is None


def test_fprintd_masked_unit_returns_none(tmp_path: Path) -> None:
    _write_unit(tmp_path, "fprintd.service")
    _mask_unit(tmp_path, "fprintd.service")

    assert fprintd.scan(SystemContext(tmp_path)) is None


@pytest.mark.nix_eval
def test_fprintd_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _write_unit(tmp_path, "fprintd.service")

    mod = fprintd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
