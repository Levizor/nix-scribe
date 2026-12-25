from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.programs.thunar import thunar
from nix_scribe.tools.eval import NixEvalResult


def _touch(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("", encoding="utf-8")


def test_thunar_discovered_by_loader() -> None:
    scanners = ScannerLoader().discover()
    assert "programs.thunar" in scanners


def test_thunar_scanner_empty(tmp_path: Path) -> None:
    context = SystemContext(tmp_path)
    assert thunar.scan(context) is None


def test_thunar_scanner_without_plugins(tmp_path: Path) -> None:
    _touch(tmp_path / "usr" / "bin" / "thunar")
    # Built-in plugins shipped with thunar itself should not be emitted.
    _touch(tmp_path / "usr" / "lib" / "thunarx-3" / "thunar-apr.so")
    _touch(tmp_path / "usr" / "lib" / "thunarx-3" / "thunar-sbr.so")
    _touch(tmp_path / "usr" / "lib" / "thunarx-3" / "thunar-uca.so")
    _touch(tmp_path / "usr" / "lib" / "thunarx-3" / "thunar-wallpaper-plugin.so")

    mod = thunar.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.plugins is None
    assert mod.resolve_claims() == {"thunar"}

    cfg = emit_config(mod, source="programs.thunar", prefix=mod.prefix)
    assert cfg.get(("programs", "thunar", "enable")).value is True
    assert cfg.get(("programs", "thunar", "plugins")) is None


def test_thunar_scanner_detects_plugins_across_distro_dirs(tmp_path: Path) -> None:
    _touch(tmp_path / "usr" / "bin" / "thunar")
    _touch(tmp_path / "usr" / "bin" / "thunar-volman")
    _touch(tmp_path / "usr" / "lib" / "thunarx-3" / "thunar-archive-plugin.so")
    _touch(tmp_path / "usr" / "lib64" / "thunarx-3" / "thunar-media-tags-plugin.so")
    _touch(
        tmp_path
        / "usr"
        / "lib"
        / "x86_64-linux-gnu"
        / "thunarx-3"
        / "thunar-shares-plugin.so"
    )
    _touch(
        tmp_path
        / "usr"
        / "lib"
        / "aarch64-linux-gnu"
        / "thunarx-3"
        / "thunar-vcs-plugin.so"
    )
    _touch(tmp_path / "usr" / "lib" / "thunarx-3" / "thunar-dropbox.so")
    _touch(tmp_path / "usr" / "lib" / "thunarx-3" / "unknown-plugin.so")

    mod = thunar.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    expected = {
        "thunar",
        "thunar-archive-plugin",
        "thunar-dropbox-plugin",
        "thunar-media-tags-plugin",
        "thunar-shares-plugin",
        "thunar-vcs-plugin",
        "thunar-volman",
    }
    assert mod.resolve_claims() == expected

    cfg = emit_config(mod, source="programs.thunar", prefix=mod.prefix)
    plugins_opt = cfg.get(("programs", "thunar", "plugins"))
    assert plugins_opt is not None
    assert plugins_opt.arguments == frozenset({"pkgs"})


def test_thunar_scanner_deduplicates_plugins(tmp_path: Path) -> None:
    _touch(tmp_path / "usr" / "bin" / "thunar")
    _touch(tmp_path / "usr" / "lib" / "thunarx-3" / "thunar-archive-plugin.so")
    _touch(tmp_path / "usr" / "lib64" / "thunarx-3" / "thunar-archive-plugin.so")

    mod = thunar.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.resolve_claims() == {"thunar", "thunar-archive-plugin"}


@pytest.mark.nix_eval
def test_thunar_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _touch(tmp_path / "usr" / "bin" / "thunar")
    _touch(tmp_path / "usr" / "bin" / "thunar-volman")
    _touch(tmp_path / "usr" / "lib" / "thunarx-3" / "thunar-archive-plugin.so")
    _touch(tmp_path / "usr" / "lib" / "thunarx-3" / "thunar-media-tags-plugin.so")
    _touch(tmp_path / "usr" / "lib" / "thunarx-3" / "thunar-shares-plugin.so")
    _touch(tmp_path / "usr" / "lib" / "thunarx-3" / "thunar-vcs-plugin.so")
    _touch(tmp_path / "usr" / "lib" / "thunarx-3" / "thunar-dropbox.so")

    mod = thunar.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
