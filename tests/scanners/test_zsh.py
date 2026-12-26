from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.modules.nixos.programs.zsh import Zsh
from nix_scribe.scanners.programs.zsh import zsh
from nix_scribe.tools.eval import NixEvalResult


def _install_zsh(root: Path) -> None:
    bin_dir = root / "usr/bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    (bin_dir / "zsh").touch()


def test_zsh_scanner_not_found(tmp_path: Path) -> None:
    context = SystemContext(tmp_path)
    assert zsh.scan(context) is None


def test_zsh_scanner_minimal(tmp_path: Path) -> None:
    _install_zsh(tmp_path)

    mod = zsh.scan(SystemContext(tmp_path))

    assert isinstance(mod, Zsh)
    assert mod.enable is True
    assert mod.resolve_claims() == {"zsh"}
    assert mod.shellAliases == {}
    assert mod.setOptions == []
    assert mod.histSize is None
    assert mod.histFile is None
    assert mod.enableBashCompletion is None
    assert mod.vteIntegration is None
    assert mod.autosuggestions is None
    assert mod.syntaxHighlighting is None
    assert mod.ohMyZsh is None

    cfg = emit_config(mod, source="programs.zsh", prefix=mod.prefix)
    assert cfg.get(("programs", "zsh", "enable")).value is True


def test_zsh_scanner_arch_and_plugins(tmp_path: Path) -> None:
    _install_zsh(tmp_path)
    etc_zsh = tmp_path / "etc/zsh"
    etc_zsh.mkdir(parents=True)
    (etc_zsh / "zshrc").write_text(
        """\
# Arch-like zshrc
alias ll='ls -la'
alias gs="git status"
setopt autocd extended_glob
HISTSIZE=50000
HISTFILE="$XDG_STATE_HOME/zsh/history"
autoload -Uz compinit && compinit
autoload -Uz bashcompinit && bashcompinit
source /etc/profile.d/vte.sh
source /usr/share/zsh/plugins/zsh-autosuggestions/zsh-autosuggestions.zsh
source /usr/share/zsh/plugins/zsh-syntax-highlighting/zsh-syntax-highlighting.zsh
""",
        encoding="utf-8",
    )

    mod = zsh.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.shellAliases == {"ll": "ls -la", "gs": "git status"}
    assert mod.setOptions == ["AUTOCD", "EXTENDED_GLOB"]
    assert mod.histSize == 50000
    assert mod.histFile == "$XDG_STATE_HOME/zsh/history"
    assert mod.enableBashCompletion is True
    assert mod.vteIntegration is True
    assert mod.autosuggestions is not None and mod.autosuggestions.enable is True
    assert mod.syntaxHighlighting is not None and mod.syntaxHighlighting.enable is True
    assert mod.ohMyZsh is None
    assert mod.resolve_claims() == {
        "zsh",
        "zsh-autosuggestions",
        "zsh-syntax-highlighting",
    }

    cfg = emit_config(mod, source="programs.zsh", prefix=mod.prefix)
    assert cfg.get(("programs", "zsh", "histSize")).value == 50000
    assert cfg.get(("programs", "zsh", "setOptions")).value == [
        "AUTOCD",
        "EXTENDED_GLOB",
    ]
    assert cfg.get(("programs", "zsh", "vteIntegration")).value is True
    assert cfg.get(("programs", "zsh", "autosuggestions", "enable")).value is True
    assert cfg.get(("programs", "zsh", "syntaxHighlighting", "enable")).value is True


def test_zsh_scanner_fedora_path_and_unconditional_history(tmp_path: Path) -> None:
    _install_zsh(tmp_path)
    etc = tmp_path / "etc"
    etc.mkdir(parents=True)
    (etc / "zshrc").write_text(
        """\
alias vi=vim
HISTSIZE=2000
HISTFILE="~/.zsh_history"
source /etc/profile.d/vte-2.91.sh
""",
        encoding="utf-8",
    )

    mod = zsh.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.shellAliases == {"vi": "vim"}
    assert mod.histSize == 2000
    assert mod.histFile == "~/.zsh_history"
    assert mod.vteIntegration is True


def test_zsh_scanner_autosuggestions_installed_plugin_only(tmp_path: Path) -> None:
    _install_zsh(tmp_path)
    plugin_dir = tmp_path / "usr/share/zsh/plugins/zsh-autosuggestions"
    plugin_dir.mkdir(parents=True)
    (plugin_dir / "zsh-autosuggestions.zsh").touch()

    mod = zsh.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.autosuggestions is not None and mod.autosuggestions.enable is True
    assert mod.resolve_claims() == {"zsh", "zsh-autosuggestions"}


def test_zsh_scanner_oh_my_zsh_installed_not_sourced(tmp_path: Path) -> None:
    _install_zsh(tmp_path)
    omz_dir = tmp_path / "usr/share/oh-my-zsh"
    omz_dir.mkdir(parents=True)
    (omz_dir / "oh-my-zsh.sh").touch()

    mod = zsh.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.ohMyZsh is None
    assert mod.resolve_claims() == {"zsh"}


def test_zsh_scanner_oh_my_zsh_sourced(tmp_path: Path) -> None:
    _install_zsh(tmp_path)
    etc_zsh = tmp_path / "etc/zsh"
    etc_zsh.mkdir(parents=True)
    (etc_zsh / "zshrc").write_text(
        """\
ZSH_THEME="agnoster"
plugins=(git docker)
source /usr/share/oh-my-zsh/oh-my-zsh.sh
""",
        encoding="utf-8",
    )

    mod = zsh.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.ohMyZsh is not None
    assert mod.ohMyZsh.enable is True
    assert mod.ohMyZsh.theme == "agnoster"
    assert mod.ohMyZsh.plugins == ["git", "docker"]
    assert mod.resolve_claims() == {"zsh", "oh-my-zsh"}


def test_zsh_scanner_discovered() -> None:
    scanners = ScannerLoader().discover()
    assert "programs.zsh" in scanners


def test_zsh_scanner_reads_zshrc_local(tmp_path: Path) -> None:
    _install_zsh(tmp_path)
    etc_zsh = tmp_path / "etc/zsh"
    etc_zsh.mkdir(parents=True)
    (etc_zsh / "zshrc.local").write_text(
        'alias ll="ls -la"\nexport HISTSIZE=50000\n',
        encoding="utf-8",
    )

    mod = zsh.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.shellAliases == {"ll": "ls -la"}
    assert mod.histSize == 50000


@pytest.mark.nix_eval
def test_zsh_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _install_zsh(tmp_path)
    etc_zsh = tmp_path / "etc/zsh"
    etc_zsh.mkdir(parents=True)
    (etc_zsh / "zshrc").write_text(
        """\
alias ll='ls -la'
setopt autocd extended_glob
HISTSIZE=50000
HISTFILE="$XDG_STATE_HOME/zsh/history"
autoload -Uz bashcompinit && bashcompinit
source /etc/profile.d/vte.sh
ZSH_THEME="robbyrussell"
plugins=(git docker)
source /usr/share/oh-my-zsh/oh-my-zsh.sh
source /usr/share/zsh/plugins/zsh-autosuggestions/zsh-autosuggestions.zsh
source /usr/share/zsh/plugins/zsh-syntax-highlighting/zsh-syntax-highlighting.zsh
""",
        encoding="utf-8",
    )

    mod = zsh.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
