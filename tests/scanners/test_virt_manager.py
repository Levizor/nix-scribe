from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.programs.virt_manager import virt_manager
from nix_scribe.tools.eval import NixEvalResult


def test_virt_manager_scanner_discovered() -> None:
    assert "programs.virt_manager" in ScannerLoader().discover()


def test_virt_manager_scanner_empty(tmp_path: Path) -> None:
    assert virt_manager.scan(SystemContext(tmp_path)) is None


def test_virt_manager_scanner_installed(tmp_path: Path) -> None:
    bin_dir = tmp_path / "usr" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "virt-manager").write_text("", encoding="utf-8")

    mod = virt_manager.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.resolve_claims() == {"virt-manager"}

    cfg = emit_config(mod, source="programs.virt_manager", prefix=mod.prefix)
    assert cfg.get(("programs", "virt-manager", "enable")).value is True


@pytest.mark.nix_eval
def test_virt_manager_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    bin_dir = tmp_path / "usr" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "virt-manager").write_text("", encoding="utf-8")

    mod = virt_manager.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
