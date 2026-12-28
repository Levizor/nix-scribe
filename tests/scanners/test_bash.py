from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.modules.nixos.programs.bash import Bash
from nix_scribe.scanners.programs.bash import bash
from nix_scribe.tools.eval import NixEvalResult


def _install_bash(tmp_path: Path) -> None:
    (tmp_path / "bin").mkdir(parents=True, exist_ok=True)
    (tmp_path / "bin/bash").touch()
    (tmp_path / "etc").mkdir(exist_ok=True)


def test_bash_scanner_discovered() -> None:
    scanners = ScannerLoader().discover()
    assert "programs.bash" in scanners


def test_bash_scanner_not_found(tmp_path: Path) -> None:
    context = SystemContext(tmp_path)
    assert bash.scan(context) is None


def test_bash_scanner_with_files(tmp_path: Path) -> None:
    _install_bash(tmp_path)
    (tmp_path / "etc/profile").write_text("export PATH=/usr/local/bin:$PATH\n")
    (tmp_path / "etc/bash.bashrc").write_text(
        "# alias commented='should-not-appear'\n"
        "alias ll='ls -la'\n"
        "alias c='#fff'\n"
        "alias -- gs=status # inline comment\n"
        "PS1='\\u@\\h:\\w\\$ '\n"
        "echo hello\n"
    )
    (tmp_path / "etc/bash_logout").write_text("clear\n")

    context = SystemContext(tmp_path)
    mod = bash.scan(context)

    assert isinstance(mod, Bash)
    assert mod.enable is True
    assert mod.completion_enable is True
    assert mod.vteIntegration is None
    assert mod.blesh_enable is None
    assert mod.undistractMe_enable is None
    assert mod.loginShellInit is None
    assert mod.interactiveShellInit is None
    assert mod.logout is None
    assert mod.promptInit is None
    assert mod.shellAliases == {"ll": "ls -la", "c": "#fff", "gs": "status"}
    assert mod.resolve_claims() == {"bash", "bash-completion"}

    cfg = mod.to_config()
    assert cfg.get(("programs", "bash", "enable")).value is True
    assert cfg.get(("programs", "bash", "shellAliases", "ll")).value == "ls -la"
    assert cfg.get(("programs", "bash", "shellAliases", "c")).value == "#fff"
    assert cfg.get(("programs", "bash", "shellAliases", "gs")).value == "status"
    assert cfg.get(("programs", "bash", "loginShellInit")) is None
    assert cfg.get(("programs", "bash", "interactiveShellInit")) is None
    assert cfg.get(("programs", "bash", "logout")) is None
    assert cfg.get(("programs", "bash", "promptInit")) is None
    assert cfg.get(("programs", "bash", "completion", "enable")).value is True


def test_bash_scanner_without_aliases(tmp_path: Path) -> None:
    _install_bash(tmp_path)
    (tmp_path / "etc/bashrc").write_text("PS1='\\u@\\h:\\w\\$ '\nexport FOO=bar\n")

    context = SystemContext(tmp_path)
    mod = bash.scan(context)

    assert isinstance(mod, Bash)
    assert mod.enable is True
    assert mod.promptInit is None
    cfg = mod.to_config()
    assert cfg.get(("programs", "bash", "enable")).value is True
    assert cfg.get(("programs", "bash", "shellAliases")) is None
    assert cfg.get(("programs", "bash", "promptInit")) is None


def test_bash_scanner_integrations_sourced(tmp_path: Path) -> None:
    _install_bash(tmp_path)
    dropin = tmp_path / "etc/bashrc.d"
    dropin.mkdir()
    (tmp_path / "etc/bashrc").write_text(
        "[ -r /etc/profile.d/vte-2.91.sh ] && . /etc/profile.d/vte-2.91.sh\n"
        "source /usr/share/blesh/ble.sh --noattach\n"
        "if [ -f /usr/share/bash-completion/bash_completion ]; then\n"
        "    . /usr/share/bash-completion/bash_completion\n"
        "fi\n"
    )
    (dropin / "50-undistract.sh").write_text(
        "source /usr/share/undistract-me/undistract-me.sh\nalias la='ls -A'\n"
    )

    mod = bash.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.vteIntegration is True
    assert mod.blesh_enable is True
    assert mod.undistractMe_enable is True
    assert mod.completion_enable is True
    assert mod.shellAliases == {"la": "ls -A"}
    assert mod.resolve_claims() == {"bash", "bash-completion", "blesh", "undistract-me"}

    cfg = mod.to_config()
    assert cfg.get(("programs", "bash", "vteIntegration")).value is True
    assert cfg.get(("programs", "bash", "blesh", "enable")).value is True
    assert cfg.get(("programs", "bash", "undistractMe", "enable")).value is True
    assert cfg.get(("programs", "bash", "completion", "enable")).value is True


def test_bash_scanner_ignores_unsourced_and_commented_integrations(
    tmp_path: Path,
) -> None:
    _install_bash(tmp_path)
    profile_d = tmp_path / "etc/profile.d"
    profile_d.mkdir()
    (profile_d / "vte-2.91.sh").write_text("# present on disk but not sourced\n")
    (profile_d / "bash_completion.sh").write_text("# present on disk\n")
    (tmp_path / "etc/bash.bashrc").write_text(
        "# source /usr/share/blesh/ble.sh\n"
        "# . /etc/profile.d/vte-2.91.sh\n"
        "# source /etc/profile.d/undistract-me.sh\n"
        "echo ok # source /usr/share/blesh/ble.sh\n"
        "# shopt -u progcomp\n"
    )

    mod = bash.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.vteIntegration is None
    assert mod.blesh_enable is None
    assert mod.undistractMe_enable is None
    assert mod.completion_enable is True
    assert mod.resolve_claims() == {"bash", "bash-completion"}


def test_bash_scanner_completion_explicitly_disabled(tmp_path: Path) -> None:
    _install_bash(tmp_path)
    (tmp_path / "etc/bash.bashrc").write_text("shopt -u progcomp\n")

    mod = bash.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.completion_enable is False
    assert mod.resolve_claims() == {"bash"}
    cfg = mod.to_config()
    assert cfg.get(("programs", "bash", "completion", "enable")).value is False


def test_bash_scanner_completion_reenabled_in_dropin(tmp_path: Path) -> None:
    _install_bash(tmp_path)
    dropin = tmp_path / "etc/bash.bashrc.d"
    dropin.mkdir()
    (tmp_path / "etc/bash.bashrc").write_text("shopt -u progcomp\n")
    (dropin / "10-completion.sh").write_text("shopt -s progcomp\n")

    mod = bash.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.completion_enable is True
    assert mod.resolve_claims() == {"bash", "bash-completion"}


@pytest.mark.nix_eval
def test_bash_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _install_bash(tmp_path)
    (tmp_path / "etc/bash.bashrc").write_text(
        "alias ll='ls -la'\n"
        "shopt -u progcomp\n"
        ". /etc/profile.d/vte-2.91.sh\n"
        "source /usr/share/blesh/ble.sh\n"
        "source /etc/profile.d/undistract-me.sh\n"
    )

    mod = bash.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
