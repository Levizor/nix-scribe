from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.services.ratbagd import ratbagd
from nix_scribe.tools.eval import NixEvalResult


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


def test_ratbagd_scanner_is_discovered() -> None:
    scanners = ScannerLoader().discover()
    assert "services.ratbagd" in scanners


def test_ratbagd_empty_and_static_unit(tmp_path: Path) -> None:
    assert ratbagd.scan(SystemContext(tmp_path)) is None

    _write_unit(tmp_path, "ratbagd.service")
    mod = ratbagd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.resolve_claims() == {"libratbag"}

    cfg = emit_config(mod, source="services.ratbagd", prefix=mod.prefix)
    assert cfg.get(("services", "ratbagd", "enable")).value is True


def test_ratbagd_enabled_and_masked(tmp_path: Path) -> None:
    _enable_unit(tmp_path, "ratbagd.service")
    mod = ratbagd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True

    _mask_unit(tmp_path, "ratbagd.service")
    assert ratbagd.scan(SystemContext(tmp_path)) is None


@pytest.mark.nix_eval
def test_ratbagd_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _write_unit(tmp_path, "ratbagd.service")

    mod = ratbagd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
