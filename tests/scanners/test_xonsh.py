from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.scanners.programs.xonsh import xonsh
from nix_scribe.tools.eval import NixEvalResult

CUSTOM_XONSHRC = """\
# System-wide xonsh configuration

$RAISE_SUBPROC_ERROR = True
if $XONSH_INTERACTIVE:
    # Load coreutils xontrib
    xontrib load coreutils
"""


def test_xonsh_scanner_empty(tmp_path: Path) -> None:
    assert xonsh.scan(SystemContext(tmp_path)) is None


def test_xonsh_scanner_binary_only(tmp_path: Path) -> None:
    bin_dir = tmp_path / "usr" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "xonsh").write_text("#!/usr/bin/python3\n", encoding="utf-8")

    mod = xonsh.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.config is None
    assert mod.resolve_claims() == {"xonsh"}

    cfg = emit_config(mod, source="programs.xonsh", prefix=mod.prefix)
    assert cfg.get(("programs", "xonsh", "enable")).value is True
    assert cfg.get(("programs", "xonsh", "config")) is None


def test_xonsh_scanner_with_etc_xonsh_xonshrc(tmp_path: Path) -> None:
    conf_dir = tmp_path / "etc" / "xonsh"
    conf_dir.mkdir(parents=True)
    (conf_dir / "xonshrc").write_text(CUSTOM_XONSHRC, encoding="utf-8")

    mod = xonsh.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.config == (
        "$RAISE_SUBPROC_ERROR = True\n"
        "if $XONSH_INTERACTIVE:\n"
        "    xontrib load coreutils"
    )
    assert mod.resolve_claims() == {"xonsh"}

    cfg = emit_config(mod, source="programs.xonsh", prefix=mod.prefix)
    assert cfg.get(("programs", "xonsh", "enable")).value is True
    assert cfg.get(("programs", "xonsh", "config")).value == mod.config


def test_xonsh_scanner_with_legacy_etc_xonshrc(tmp_path: Path) -> None:
    etc_dir = tmp_path / "etc"
    etc_dir.mkdir(parents=True)
    (etc_dir / "xonshrc").write_text("$XONSH_SHOW_TRACEBACK = True\n", encoding="utf-8")

    mod = xonsh.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.config == "$XONSH_SHOW_TRACEBACK = True"


def test_xonsh_scanner_prefers_etc_xonsh_xonshrc_over_legacy(tmp_path: Path) -> None:
    etc_dir = tmp_path / "etc"
    conf_dir = etc_dir / "xonsh"
    conf_dir.mkdir(parents=True)
    (conf_dir / "xonshrc").write_text("$PRIMARY = 1\n", encoding="utf-8")
    (etc_dir / "xonshrc").write_text("$LEGACY = 1\n", encoding="utf-8")

    mod = xonsh.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.config == "$PRIMARY = 1"


def test_xonsh_scanner_ignores_comments_only_config(tmp_path: Path) -> None:
    conf_dir = tmp_path / "etc" / "xonsh"
    conf_dir.mkdir(parents=True)
    (conf_dir / "xonshrc").write_text(
        "# comment only\n\n  # indented\n", encoding="utf-8"
    )

    mod = xonsh.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.config is None


@pytest.mark.nix_eval
def test_xonsh_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    conf_dir = tmp_path / "etc" / "xonsh"
    conf_dir.mkdir(parents=True)
    (conf_dir / "xonshrc").write_text(CUSTOM_XONSHRC, encoding="utf-8")

    mod = xonsh.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
