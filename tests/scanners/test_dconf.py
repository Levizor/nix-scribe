from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.programs.dconf import dconf
from nix_scribe.tools.eval import NixEvalResult


def test_dconf_scanner_discovered() -> None:
    assert "programs.dconf" in ScannerLoader().discover()


def test_dconf_scanner_empty(tmp_path: Path) -> None:
    assert dconf.scan(SystemContext(tmp_path)) is None


def test_dconf_scanner_binary(tmp_path: Path) -> None:
    bin_dir = tmp_path / "usr" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "dconf").write_text("", encoding="utf-8")

    mod = dconf.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.resolve_claims() == {"dconf"}

    cfg = emit_config(mod, source="programs.dconf", prefix=mod.prefix)
    assert cfg.get(("programs", "dconf", "enable")).value is True


def test_dconf_scanner_db_dir(tmp_path: Path) -> None:
    db_dir = tmp_path / "etc" / "dconf" / "db"
    db_dir.mkdir(parents=True)

    mod = dconf.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.resolve_claims() == {"dconf"}


def test_dconf_scanner_db_file_ignored(tmp_path: Path) -> None:
    dconf_dir = tmp_path / "etc" / "dconf"
    dconf_dir.mkdir(parents=True)
    (dconf_dir / "db").write_text("", encoding="utf-8")

    assert dconf.scan(SystemContext(tmp_path)) is None


@pytest.mark.nix_eval
def test_dconf_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    bin_dir = tmp_path / "usr" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "dconf").write_text("", encoding="utf-8")

    mod = dconf.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
