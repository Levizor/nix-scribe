from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.modules.nixos.programs.neovim import Neovim
from nix_scribe.scanners.programs.neovim import neovim
from nix_scribe.tools.eval import NixEvalResult


def test_neovim_scanner_discovered() -> None:
    scanners = ScannerLoader().discover()
    assert "programs.neovim" in scanners


def test_neovim_scanner_not_found(tmp_path: Path) -> None:
    context = SystemContext(tmp_path)
    assert neovim.scan(context) is None


def test_neovim_scanner_basic(tmp_path: Path) -> None:
    bin_dir = tmp_path / "usr" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "nvim").touch()

    mod = neovim.scan(SystemContext(tmp_path))

    assert isinstance(mod, Neovim)
    assert mod.enable is True
    assert not mod.defaultEditor
    assert not mod.viAlias
    assert not mod.vimAlias
    assert mod.resolve_claims() == {"neovim"}

    cfg = emit_config(mod, source="programs.neovim", prefix=mod.prefix)
    assert cfg.get(("programs", "neovim", "enable")).value is True
    assert ("programs", "neovim", "defaultEditor") not in cfg
    assert ("programs", "neovim", "viAlias") not in cfg
    assert ("programs", "neovim", "vimAlias") not in cfg


def test_neovim_scanner_default_editor_symlink_chain(tmp_path: Path) -> None:
    bin_dir = tmp_path / "usr" / "bin"
    alt_dir = tmp_path / "etc" / "alternatives"
    bin_dir.mkdir(parents=True)
    alt_dir.mkdir(parents=True)
    (bin_dir / "nvim").touch()
    (alt_dir / "editor").symlink_to("/usr/bin/nvim")
    (bin_dir / "editor").symlink_to("/etc/alternatives/editor")

    mod = neovim.scan(SystemContext(tmp_path))

    assert isinstance(mod, Neovim)
    assert mod.defaultEditor is True

    cfg = emit_config(mod, source="programs.neovim", prefix=mod.prefix)
    assert cfg.get(("programs", "neovim", "defaultEditor")).value is True


@pytest.mark.parametrize(
    ("filename", "content", "expected"),
    [
        ("profile", 'export EDITOR="nvim"\n', True),
        ("environment", "EDITOR=nvim\n", True),
        ("profile", "export VISUAL=/usr/local/bin/nvim\n", True),
        ("profile", "export EDITOR=vim\n", False),
        ("environment", "EDITOR=nano\n", False),
    ],
)
def test_neovim_scanner_default_editor_env(
    tmp_path: Path, filename: str, content: str, expected: bool
) -> None:
    bin_dir = tmp_path / "usr" / "bin"
    etc_dir = tmp_path / "etc"
    bin_dir.mkdir(parents=True)
    etc_dir.mkdir()
    (bin_dir / "nvim").touch()
    (etc_dir / filename).write_text(content, encoding="utf-8")

    mod = neovim.scan(SystemContext(tmp_path))

    assert isinstance(mod, Neovim)
    assert bool(mod.defaultEditor) is expected


def test_neovim_scanner_vi_and_vim_aliases(tmp_path: Path) -> None:
    bin_dir = tmp_path / "usr" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "nvim").touch()
    (bin_dir / "vi").symlink_to("nvim")
    (bin_dir / "vim").symlink_to("/usr/bin/nvim")

    mod = neovim.scan(SystemContext(tmp_path))

    assert isinstance(mod, Neovim)
    assert mod.viAlias is True
    assert mod.vimAlias is True

    cfg = emit_config(mod, source="programs.neovim", prefix=mod.prefix)
    assert cfg.get(("programs", "neovim", "viAlias")).value is True
    assert cfg.get(("programs", "neovim", "vimAlias")).value is True


def test_neovim_scanner_ignores_non_nvim_vi_and_vim(tmp_path: Path) -> None:
    bin_dir = tmp_path / "usr" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "nvim").touch()
    (bin_dir / "vi").touch()
    (bin_dir / "vim").symlink_to("/usr/bin/vim.basic")

    mod = neovim.scan(SystemContext(tmp_path))

    assert isinstance(mod, Neovim)
    assert not mod.viAlias
    assert not mod.vimAlias


@pytest.mark.nix_eval
def test_neovim_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    bin_dir = tmp_path / "usr" / "bin"
    etc_dir = tmp_path / "etc"
    bin_dir.mkdir(parents=True)
    etc_dir.mkdir()
    (bin_dir / "nvim").touch()
    (bin_dir / "vi").symlink_to("nvim")
    (bin_dir / "vim").symlink_to("/usr/bin/nvim")
    (etc_dir / "environment").write_text("EDITOR=nvim\n", encoding="utf-8")

    mod = neovim.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
