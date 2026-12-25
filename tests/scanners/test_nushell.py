from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.programs.nushell import NUSHELL_PLUGINS, nushell
from nix_scribe.tools.eval import NixEvalResult


def _touch(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("", encoding="utf-8")


def test_nushell_discovered_by_loader() -> None:
    scanners = ScannerLoader().discover()
    assert "programs.nushell" in scanners


def test_nushell_scanner_empty(tmp_path: Path) -> None:
    context = SystemContext(tmp_path)
    assert nushell.scan(context) is None


def test_nushell_scanner_without_plugins(tmp_path: Path) -> None:
    _touch(tmp_path / "usr" / "bin" / "nu")
    # Arch ships test/internal plugin binaries with no nixpkgs package.
    _touch(tmp_path / "usr" / "bin" / "nu_plugin_example")
    _touch(tmp_path / "usr" / "bin" / "nu_plugin_custom_values")
    _touch(tmp_path / "usr" / "bin" / "nu_plugin_inc")
    _touch(tmp_path / "usr" / "bin" / "nu_plugin_stress_internals")
    # EOL in nixpkgs since nushell 0.114.0.
    _touch(tmp_path / "usr" / "bin" / "nu_plugin_semver")

    mod = nushell.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.plugins is None
    assert mod.resolve_claims() == {"nushell"}

    cfg = emit_config(mod, source="programs.nushell", prefix=mod.prefix)
    assert cfg.get(("programs", "nushell", "enable")).value is True
    assert cfg.get(("programs", "nushell", "plugins")) is None


def test_nushell_scanner_detects_and_deduplicates_plugins(tmp_path: Path) -> None:
    _touch(tmp_path / "usr" / "bin" / "nu")
    _touch(tmp_path / "usr" / "bin" / "nu_plugin_query")
    _touch(tmp_path / "usr" / "bin" / "nu_plugin_formats")
    _touch(tmp_path / "usr" / "local" / "bin" / "nu_plugin_formats")
    _touch(tmp_path / "usr" / "bin" / "nu_plugin_gstat")
    _touch(tmp_path / "usr" / "bin" / "nu_plugin_polars")
    _touch(tmp_path / "usr" / "bin" / "nu_plugin_unknown")

    mod = nushell.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    expected = {
        "nushell",
        "nushellPlugins.formats",
        "nushellPlugins.gstat",
        "nushellPlugins.polars",
        "nushellPlugins.query",
    }
    assert mod.resolve_claims() == expected

    cfg = emit_config(mod, source="programs.nushell", prefix=mod.prefix)
    plugins_opt = cfg.get(("programs", "nushell", "plugins"))
    assert plugins_opt is not None
    assert plugins_opt.arguments == frozenset({"pkgs"})


@pytest.mark.nix_eval
def test_nushell_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _touch(tmp_path / "usr" / "bin" / "nu")
    for binary in NUSHELL_PLUGINS:
        _touch(tmp_path / "usr" / "bin" / binary)

    mod = nushell.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
