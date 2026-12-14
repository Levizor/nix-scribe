from nix_scribe.lib.context import SystemContext
from nix_scribe.modules.nixos.programs.bash import Bash
from nix_scribe.scanners.programs.bash import bash


def test_bash_scanner_not_found(tmp_path):
    context = SystemContext(tmp_path)
    assert bash.scan(context) is None


def test_bash_scanner_with_files(tmp_path):
    (tmp_path / "bin").mkdir(parents=True)
    (tmp_path / "bin/bash").touch()
    (tmp_path / "etc").mkdir()
    (tmp_path / "etc/profile").write_text("export PATH=/usr/local/bin:$PATH\n")
    (tmp_path / "etc/bash.bashrc").write_text(
        "alias ll='ls -la'\nPS1='\\u@\\h:\\w\\$ '\necho hello\n"
    )
    (tmp_path / "etc/bash_logout").write_text("clear\n")

    context = SystemContext(tmp_path)
    mod = bash.scan(context)

    assert isinstance(mod, Bash)
    assert mod.enable is True
    assert mod.loginShellInit is None
    assert mod.interactiveShellInit is None
    assert mod.logout is None
    assert mod.promptInit is None
    assert mod.shellAliases == {"ll": "ls -la"}
    assert mod.resolve_claims() == {"bash"}

    cfg = mod.to_config()
    assert cfg.get(("programs", "bash", "enable")).value is True
    assert cfg.get(("programs", "bash", "shellAliases", "ll")).value == "ls -la"
    assert cfg.get(("programs", "bash", "loginShellInit")) is None
    assert cfg.get(("programs", "bash", "interactiveShellInit")) is None
    assert cfg.get(("programs", "bash", "logout")) is None
    assert cfg.get(("programs", "bash", "promptInit")) is None


def test_bash_scanner_without_aliases(tmp_path):
    (tmp_path / "bin").mkdir(parents=True)
    (tmp_path / "bin/bash").touch()
    (tmp_path / "etc").mkdir()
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
