from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.programs.direnv import direnv
from nix_scribe.tools.eval import NixEvalResult

SAMPLE_DIRENV_TOML = """\
[global]
log_format = "-"
log_filter = "^$"
load_dotenv = true
strict_env = false

[whitelist]
prefix = [ "/home/alice/projects" ]
exact = [ "/srv/app/.envrc" ]
"""


def _add_direnv_binary(root: Path) -> None:
    bin_path = root / "usr" / "bin" / "direnv"
    bin_path.parent.mkdir(parents=True, exist_ok=True)
    bin_path.write_text("#!/bin/sh\n", encoding="utf-8")


def _write_direnv_toml(root: Path, content: str) -> None:
    config_path = root / "etc" / "direnv" / "direnv.toml"
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(content, encoding="utf-8")


def test_direnv_scanner_discovered() -> None:
    assert "programs.direnv" in ScannerLoader().discover()


def test_direnv_scanner_empty_root(tmp_path: Path) -> None:
    assert direnv.scan(SystemContext(tmp_path)) is None


def test_direnv_scanner_binary_only(tmp_path: Path) -> None:
    _add_direnv_binary(tmp_path)

    mod = direnv.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert not mod.settings
    assert mod.resolve_claims() == {"direnv"}

    cfg = emit_config(mod, source="programs.direnv", prefix=mod.prefix)
    assert cfg.get(("programs", "direnv", "enable")).value is True
    assert cfg.get(("programs", "direnv", "settings")) is None


def test_direnv_scanner_with_toml_config(tmp_path: Path) -> None:
    _add_direnv_binary(tmp_path)
    _write_direnv_toml(tmp_path, SAMPLE_DIRENV_TOML)

    mod = direnv.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.settings == {
        "global": {
            "log_format": "-",
            "log_filter": "^$",
            "load_dotenv": True,
            "strict_env": False,
        },
        "whitelist": {
            "prefix": ["/home/alice/projects"],
            "exact": ["/srv/app/.envrc"],
        },
    }
    assert mod.resolve_claims() == {"direnv"}

    cfg = emit_config(mod, source="programs.direnv", prefix=mod.prefix)
    assert cfg.get(("programs", "direnv", "enable")).value is True
    assert (
        cfg.get(("programs", "direnv", "settings", "global", "log_format")).value == "-"
    )
    assert (
        cfg.get(("programs", "direnv", "settings", "global", "log_filter")).value
        == "^$"
    )
    assert (
        cfg.get(("programs", "direnv", "settings", "global", "load_dotenv")).value
        is True
    )
    assert (
        cfg.get(("programs", "direnv", "settings", "global", "strict_env")).value
        is False
    )
    assert cfg.get(("programs", "direnv", "settings", "whitelist", "prefix")).value == [
        "/home/alice/projects"
    ]
    assert cfg.get(("programs", "direnv", "settings", "whitelist", "exact")).value == [
        "/srv/app/.envrc"
    ]


def test_direnv_scanner_config_only(tmp_path: Path) -> None:
    _write_direnv_toml(tmp_path, "[global]\nload_dotenv = true\n")

    mod = direnv.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.settings == {"global": {"load_dotenv": True}}


def test_direnv_scanner_empty_or_malformed_toml(tmp_path: Path) -> None:
    _add_direnv_binary(tmp_path)
    _write_direnv_toml(tmp_path, "[broken\nkey = ")

    mod = direnv.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert not mod.settings


@pytest.mark.nix_eval
def test_direnv_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _add_direnv_binary(tmp_path)
    _write_direnv_toml(tmp_path, SAMPLE_DIRENV_TOML)

    mod = direnv.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
