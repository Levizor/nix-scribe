from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.programs.starship import starship
from nix_scribe.tools.eval import NixEvalResult

MOCK_STARSHIP_TOML = """\
add_newline = false
command_timeout = 1000

[character]
success_symbol = "[➜](bold green)"
error_symbol = "[✗](bold red)"

[directory]
truncation_length = 3
truncate_to_repo = true
"""


def _install_starship(root: Path) -> None:
    bin_dir = root / "usr" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    binary = bin_dir / "starship"
    binary.write_text("#!/bin/sh\n", encoding="utf-8")
    binary.chmod(0o755)


def test_starship_scanner_empty(tmp_path: Path) -> None:
    assert starship.scan(SystemContext(tmp_path)) is None


def test_starship_scanner_config_without_binary(tmp_path: Path) -> None:
    etc_dir = tmp_path / "etc"
    etc_dir.mkdir(parents=True)
    (etc_dir / "starship.toml").write_text(MOCK_STARSHIP_TOML, encoding="utf-8")

    assert starship.scan(SystemContext(tmp_path)) is None


def test_starship_scanner_binary_only(tmp_path: Path) -> None:
    _install_starship(tmp_path)

    mod = starship.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert not mod.settings
    assert mod.resolve_claims() == {"starship"}

    cfg = emit_config(mod, source="programs.starship", prefix=mod.prefix)
    assert cfg.get(("programs", "starship", "enable")).value is True
    assert cfg.get(("programs", "starship", "settings")) is None


def test_starship_scanner_with_config(tmp_path: Path) -> None:
    _install_starship(tmp_path)
    etc_dir = tmp_path / "etc"
    etc_dir.mkdir(parents=True)
    (etc_dir / "starship.toml").write_text(MOCK_STARSHIP_TOML, encoding="utf-8")

    mod = starship.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.resolve_claims() == {"starship"}
    assert mod.settings == {
        "add_newline": False,
        "command_timeout": 1000,
        "character": {
            "success_symbol": "[➜](bold green)",
            "error_symbol": "[✗](bold red)",
        },
        "directory": {
            "truncation_length": 3,
            "truncate_to_repo": True,
        },
    }

    cfg = emit_config(mod, source="programs.starship", prefix=mod.prefix)
    assert cfg.get(("programs", "starship", "enable")).value is True
    assert cfg.get(("programs", "starship", "settings", "add_newline")).value is False
    assert (
        cfg.get(("programs", "starship", "settings", "command_timeout")).value == 1000
    )
    assert (
        cfg.get(
            ("programs", "starship", "settings", "character", "success_symbol")
        ).value
        == "[➜](bold green)"
    )
    assert (
        cfg.get(
            ("programs", "starship", "settings", "directory", "truncation_length")
        ).value
        == 3
    )


def test_starship_scanner_ignores_empty_or_malformed_config(tmp_path: Path) -> None:
    _install_starship(tmp_path)
    etc_dir = tmp_path / "etc"
    etc_dir.mkdir(parents=True)

    (etc_dir / "starship.toml").write_text("# comment only\n", encoding="utf-8")
    mod = starship.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert not mod.settings

    (etc_dir / "starship.toml").write_text("[broken\nkey = ", encoding="utf-8")
    mod = starship.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert not mod.settings


def test_starship_scanner_discovered() -> None:
    scanners = ScannerLoader().discover()
    assert "programs.starship" in scanners


@pytest.mark.nix_eval
def test_starship_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _install_starship(tmp_path)
    etc_dir = tmp_path / "etc"
    etc_dir.mkdir(parents=True)
    (etc_dir / "starship.toml").write_text(MOCK_STARSHIP_TOML, encoding="utf-8")

    mod = starship.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
