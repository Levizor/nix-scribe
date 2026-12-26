from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.modules.nixos.programs.fish import Fish
from nix_scribe.scanners.programs.fish import fish
from nix_scribe.tools.eval import NixEvalResult

MOCK_CONFD_ALIASES = """\
# /etc/fish/conf.d/10-aliases.fish
alias ll 'ls -la'
alias gs git status
alias overridden 'from conf.d'
"""

MOCK_CONFD_IGNORED = """\
# Not a .fish file, must be ignored
alias nope 'echo nope'
"""

MOCK_CONFIG_FISH = """\
# /etc/fish/config.fish
set -gx LANG C.UTF-8
alias overridden='from config.fish'
abbr -a gco git checkout
abbr --add -- npu 'nix-prefetch-url'
if status is-interactive
    alias nested_skip 'echo skip'
end
function helper
    echo hi
end
"""


def test_fish_scanner_discovered() -> None:
    scanners = ScannerLoader().discover()
    assert "programs.fish" in scanners


def test_fish_scanner_not_found(tmp_path: Path) -> None:
    context = SystemContext(tmp_path)
    assert fish.scan(context) is None


def test_fish_scanner_found_without_config(tmp_path: Path) -> None:
    (tmp_path / "usr/bin").mkdir(parents=True)
    (tmp_path / "usr/bin/fish").touch()

    context = SystemContext(tmp_path)
    mod = fish.scan(context)

    assert isinstance(mod, Fish)
    assert mod.enable is True
    assert mod.shellAliases == {}
    assert mod.shellAbbrs == {}
    assert mod.resolve_claims() == {"fish"}

    cfg = emit_config(mod, source="programs.fish", prefix=mod.prefix)
    assert cfg.get(("programs", "fish", "enable")).value is True
    assert cfg.get(("programs", "fish", "shellAliases")) is None
    assert cfg.get(("programs", "fish", "shellAbbrs")) is None


def test_fish_scanner_extracts_aliases_and_abbrs(tmp_path: Path) -> None:
    (tmp_path / "usr/bin").mkdir(parents=True)
    (tmp_path / "usr/bin/fish").touch()
    conf_d = tmp_path / "etc/fish/conf.d"
    conf_d.mkdir(parents=True)
    (conf_d / "10-aliases.fish").write_text(MOCK_CONFD_ALIASES, encoding="utf-8")
    (conf_d / "README.txt").write_text(MOCK_CONFD_IGNORED, encoding="utf-8")
    (tmp_path / "etc/fish/config.fish").write_text(MOCK_CONFIG_FISH, encoding="utf-8")

    context = SystemContext(tmp_path)
    mod = fish.scan(context)

    assert isinstance(mod, Fish)
    assert mod.enable is True
    assert mod.shellAliases == {
        "ll": "ls -la",
        "gs": "git status",
        "overridden": "from config.fish",
    }
    assert mod.shellAbbrs == {
        "gco": "git checkout",
        "npu": "nix-prefetch-url",
    }
    assert mod.resolve_claims() == {"fish"}

    cfg = emit_config(mod, source="programs.fish", prefix=mod.prefix)
    assert cfg.get(("programs", "fish", "enable")).value is True
    assert cfg.get(("programs", "fish", "shellAliases", "ll")).value == "ls -la"
    assert (
        cfg.get(("programs", "fish", "shellAliases", "overridden")).value
        == "from config.fish"
    )
    assert cfg.get(("programs", "fish", "shellAbbrs", "gco")).value == "git checkout"


@pytest.mark.nix_eval
def test_fish_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    (tmp_path / "usr/bin").mkdir(parents=True)
    (tmp_path / "usr/bin/fish").touch()
    conf_d = tmp_path / "etc/fish/conf.d"
    conf_d.mkdir(parents=True)
    (conf_d / "10-aliases.fish").write_text(MOCK_CONFD_ALIASES, encoding="utf-8")
    (tmp_path / "etc/fish/config.fish").write_text(MOCK_CONFIG_FISH, encoding="utf-8")

    mod = fish.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
