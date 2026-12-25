from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.programs.tmux import tmux
from nix_scribe.tools.eval import NixEvalResult

CUSTOM_TMUX_CONF = """\
# System-wide tmux settings
set -g mouse on
set -g default-terminal "screen-256color"
"""

COMMENT_ONLY_TMUX_CONF = """\
# Default stock /etc/tmux.conf
# set -g mouse on

"""


def _install_tmux_binary(root: Path) -> None:
    bin_path = root / "usr" / "bin" / "tmux"
    bin_path.parent.mkdir(parents=True, exist_ok=True)
    bin_path.write_text("", encoding="utf-8")


def test_tmux_empty_root(tmp_path: Path) -> None:
    assert tmux.scan(SystemContext(tmp_path)) is None


def test_tmux_config_without_binary(tmp_path: Path) -> None:
    conf_path = tmp_path / "etc" / "tmux.conf"
    conf_path.parent.mkdir(parents=True)
    conf_path.write_text(CUSTOM_TMUX_CONF, encoding="utf-8")

    assert tmux.scan(SystemContext(tmp_path)) is None


def test_tmux_binary_only(tmp_path: Path) -> None:
    _install_tmux_binary(tmp_path)

    mod = tmux.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.extraConfig is None
    assert mod.resolve_claims() == {"tmux"}

    cfg = emit_config(mod, source="programs.tmux", prefix=mod.prefix)
    assert cfg.get(("programs", "tmux", "enable")).value is True
    assert cfg.get(("programs", "tmux", "extraConfig")) is None


def test_tmux_comment_only_config_skipped(tmp_path: Path) -> None:
    _install_tmux_binary(tmp_path)
    conf_path = tmp_path / "etc" / "tmux.conf"
    conf_path.parent.mkdir(parents=True)
    conf_path.write_text(COMMENT_ONLY_TMUX_CONF, encoding="utf-8")

    mod = tmux.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.extraConfig is None


def test_tmux_custom_config(tmp_path: Path) -> None:
    _install_tmux_binary(tmp_path)
    conf_path = tmp_path / "etc" / "tmux.conf"
    conf_path.parent.mkdir(parents=True)
    conf_path.write_text(CUSTOM_TMUX_CONF, encoding="utf-8")

    mod = tmux.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.extraConfig == CUSTOM_TMUX_CONF
    assert mod.resolve_claims() == {"tmux"}

    cfg = emit_config(mod, source="programs.tmux", prefix=mod.prefix)
    assert cfg.get(("programs", "tmux", "enable")).value is True
    assert cfg.get(("programs", "tmux", "extraConfig")).value == CUSTOM_TMUX_CONF


def test_tmux_discovered_by_loader() -> None:
    scanners = ScannerLoader().discover()
    assert "programs.tmux" in scanners


@pytest.mark.nix_eval
def test_tmux_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _install_tmux_binary(tmp_path)
    conf_path = tmp_path / "etc" / "tmux.conf"
    conf_path.parent.mkdir(parents=True)
    conf_path.write_text(CUSTOM_TMUX_CONF, encoding="utf-8")

    mod = tmux.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
