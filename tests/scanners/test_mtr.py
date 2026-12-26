from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.export.expr import nix_raw
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.scanners.programs.mtr import mtr
from nix_scribe.tools.eval import NixEvalResult


def _touch_executable(root: Path, name: str) -> None:
    binary = root / "usr" / "bin" / name
    binary.parent.mkdir(parents=True, exist_ok=True)
    binary.write_text("", encoding="utf-8")
    binary.chmod(0o755)


def test_mtr_scanner_empty(tmp_path: Path) -> None:
    assert mtr.scan(SystemContext(tmp_path)) is None


def test_mtr_scanner_cli_binary(tmp_path: Path) -> None:
    _touch_executable(tmp_path, "mtr")
    _touch_executable(tmp_path, "mtr-packet")

    mod = mtr.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.package is None
    assert mod.resolve_claims() == {"mtr"}

    cfg = emit_config(mod, source="programs.mtr", prefix=mod.prefix)
    assert cfg.get(("programs", "mtr", "enable")).value is True
    assert cfg.get(("programs", "mtr", "package")) is None


def test_mtr_scanner_with_xmtr_gui(tmp_path: Path) -> None:
    _touch_executable(tmp_path, "mtr")
    _touch_executable(tmp_path, "mtr-packet")
    _touch_executable(tmp_path, "xmtr")

    mod = mtr.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.package == nix_raw("pkgs.mtr-gui")
    assert mod.resolve_claims() == {"mtr", "mtr-gui"}

    cfg = emit_config(mod, source="programs.mtr", prefix=mod.prefix)
    assert cfg.get(("programs", "mtr", "enable")).value is True
    assert cfg.get(("programs", "mtr", "package")).value == nix_raw("pkgs.mtr-gui")


@pytest.mark.nix_eval
def test_mtr_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _touch_executable(tmp_path, "mtr")

    mod = mtr.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok


@pytest.mark.nix_eval
def test_mtr_gui_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _touch_executable(tmp_path, "mtr")
    _touch_executable(tmp_path, "xmtr")

    mod = mtr.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
