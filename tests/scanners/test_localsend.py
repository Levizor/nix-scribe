from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.modules.nixos.networking.firewall import PortClaim
from nix_scribe.scanners.programs.localsend import localsend
from nix_scribe.tools.eval import NixEvalResult


def test_localsend_scanner_is_discovered() -> None:
    scanners = ScannerLoader().discover()
    assert "programs.localsend" in scanners


def test_localsend_empty_root(tmp_path: Path) -> None:
    assert localsend.scan(SystemContext(tmp_path)) is None


@pytest.mark.parametrize("binary", ["localsend_app", "localsend"])
def test_localsend_binary(tmp_path: Path, binary: str) -> None:
    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / binary).touch()

    mod = localsend.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.resolve_claims() == {
        "localsend",
        PortClaim("tcp", 53317),
        PortClaim("udp", 53317),
    }

    cfg = emit_config(mod, source="programs.localsend", prefix=mod.prefix)
    assert cfg.get(("programs", "localsend", "enable")).value is True


@pytest.mark.nix_eval
def test_localsend_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "localsend_app").touch()

    mod = localsend.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
