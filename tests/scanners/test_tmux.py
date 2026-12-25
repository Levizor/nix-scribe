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
set -g base-index 1
set -s escape-time 0
set -g history-limit 5000
set -g mode-keys vi
set -g default-terminal "screen-256color"
set -g prefix C-a
setw -g clock-mode-style 24
setw -g aggressive-resize on
new-session -A -s 0
set -g @plugin 'tmux-plugins/tmux-sensible'
run-shell /usr/share/tmux-plugins/tmux-resurrect/resurrect.tmux
set -g @plugin 'catppuccin/tmux'
set -g @plugin 'unknown/custom-plugin'
set -g mouse on
"""

DEFAULT_VALUES_TMUX_CONF = """\
set -g base-index 0
set -s escape-time 500
set -g history-limit 2000
set -g mode-keys emacs
set -g default-terminal "screen"
set -g prefix C-b
setw -g clock-mode-style 12
setw -g aggressive-resize off
"""

UNMAPPED_ONLY_TMUX_CONF = """\
set -g mouse on
set -ga terminal-overrides ",xterm-256color:Tc"
new-session -s work
set -g prefix M-a
"""

COMMENT_ONLY_TMUX_CONF = """\
# Default stock /etc/tmux.conf
# set -g mouse on

"""


def _install_tmux_binary(root: Path) -> None:
    bin_path = root / "usr" / "bin" / "tmux"
    bin_path.parent.mkdir(parents=True, exist_ok=True)
    bin_path.write_text("", encoding="utf-8")


def _write_tmux_conf(root: Path, content: str) -> None:
    conf_path = root / "etc" / "tmux.conf"
    conf_path.parent.mkdir(parents=True, exist_ok=True)
    conf_path.write_text(content, encoding="utf-8")


def test_tmux_empty_root(tmp_path: Path) -> None:
    assert tmux.scan(SystemContext(tmp_path)) is None


def test_tmux_config_without_binary(tmp_path: Path) -> None:
    _write_tmux_conf(tmp_path, CUSTOM_TMUX_CONF)
    assert tmux.scan(SystemContext(tmp_path)) is None


def test_tmux_binary_only(tmp_path: Path) -> None:
    _install_tmux_binary(tmp_path)

    mod = tmux.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.extraConfig is None
    assert mod.plugins is None
    assert mod.resolve_claims() == {"tmux"}

    cfg = emit_config(mod, source="programs.tmux", prefix=mod.prefix)
    assert cfg.get(("programs", "tmux", "enable")).value is True
    assert cfg.get(("programs", "tmux", "extraConfig")) is None


def test_tmux_comment_only_config_skipped(tmp_path: Path) -> None:
    _install_tmux_binary(tmp_path)
    _write_tmux_conf(tmp_path, COMMENT_ONLY_TMUX_CONF)

    mod = tmux.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.extraConfig is None


def test_tmux_custom_config_maps_options_and_plugins(tmp_path: Path) -> None:
    _install_tmux_binary(tmp_path)
    _write_tmux_conf(tmp_path, CUSTOM_TMUX_CONF)

    mod = tmux.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.baseIndex == 1
    assert mod.escapeTime == 0
    assert mod.historyLimit == 5000
    assert mod.keyMode == "vi"
    assert mod.terminal == "screen-256color"
    assert mod.shortcut == "a"
    assert mod.clock24 is True
    assert mod.aggressiveResize is True
    assert mod.newSession is True
    assert mod.extraConfig == "set -g @plugin 'unknown/custom-plugin'\nset -g mouse on"
    assert mod.resolve_claims() == {
        "tmux",
        "tmuxPlugins.catppuccin",
        "tmuxPlugins.resurrect",
        "tmuxPlugins.sensible",
    }

    cfg = emit_config(mod, source="programs.tmux", prefix=mod.prefix)
    assert cfg.get(("programs", "tmux", "enable")).value is True
    assert cfg.get(("programs", "tmux", "baseIndex")).value == 1
    assert cfg.get(("programs", "tmux", "escapeTime")).value == 0
    assert cfg.get(("programs", "tmux", "historyLimit")).value == 5000
    assert cfg.get(("programs", "tmux", "keyMode")).value == "vi"
    assert cfg.get(("programs", "tmux", "terminal")).value == "screen-256color"
    assert cfg.get(("programs", "tmux", "shortcut")).value == "a"
    assert cfg.get(("programs", "tmux", "clock24")).value is True
    assert cfg.get(("programs", "tmux", "aggressiveResize")).value is True
    assert cfg.get(("programs", "tmux", "newSession")).value is True
    assert cfg.get(("programs", "tmux", "plugins")) is not None
    assert cfg.get(("programs", "tmux", "extraConfig")).value == (
        "set -g @plugin 'unknown/custom-plugin'\nset -g mouse on"
    )


def test_tmux_assigns_observed_defaults_unconditionally(tmp_path: Path) -> None:
    _install_tmux_binary(tmp_path)
    _write_tmux_conf(tmp_path, DEFAULT_VALUES_TMUX_CONF)

    mod = tmux.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.baseIndex == 0
    assert mod.escapeTime == 500
    assert mod.historyLimit == 2000
    assert mod.keyMode == "emacs"
    assert mod.terminal == "screen"
    assert mod.shortcut == "b"
    assert mod.clock24 is False
    assert mod.aggressiveResize is False
    assert mod.extraConfig is None


def test_tmux_preserves_unmapped_directives_in_extra_config(tmp_path: Path) -> None:
    _install_tmux_binary(tmp_path)
    _write_tmux_conf(tmp_path, UNMAPPED_ONLY_TMUX_CONF)

    mod = tmux.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.newSession is None
    assert mod.shortcut is None
    assert mod.extraConfig == UNMAPPED_ONLY_TMUX_CONF.strip()


def test_tmux_discovered_by_loader() -> None:
    scanners = ScannerLoader().discover()
    assert "programs.tmux" in scanners


@pytest.mark.nix_eval
def test_tmux_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _install_tmux_binary(tmp_path)
    _write_tmux_conf(tmp_path, CUSTOM_TMUX_CONF)

    mod = tmux.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
