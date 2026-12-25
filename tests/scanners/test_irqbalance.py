from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.services.irqbalance import irqbalance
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


def test_irqbalance_scanner_is_discovered() -> None:
    scanners = ScannerLoader().discover()
    assert "services.irqbalance" in scanners


def test_irqbalance_empty_and_disabled_unit(tmp_path: Path) -> None:
    assert irqbalance.scan(SystemContext(tmp_path)) is None

    _write_unit(tmp_path, "irqbalance.service")
    assert irqbalance.scan(SystemContext(tmp_path)) is None


def test_irqbalance_ignores_unenabled_env_file(tmp_path: Path) -> None:
    default_dir = tmp_path / "etc/default"
    default_dir.mkdir(parents=True)
    (default_dir / "irqbalance").write_text("#IRQBALANCE_ARGS=\n", encoding="utf-8")

    assert irqbalance.scan(SystemContext(tmp_path)) is None


def test_irqbalance_enabled_and_masked(tmp_path: Path) -> None:
    _enable_unit(tmp_path, "irqbalance.service")

    mod = irqbalance.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.resolve_claims() == {"irqbalance"}

    cfg = emit_config(mod, source="services.irqbalance", prefix=mod.prefix)
    assert cfg.get(("services", "irqbalance", "enable")).value is True

    _mask_unit(tmp_path, "irqbalance.service")
    assert irqbalance.scan(SystemContext(tmp_path)) is None


@pytest.mark.nix_eval
def test_irqbalance_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _enable_unit(tmp_path, "irqbalance.service")

    mod = irqbalance.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
