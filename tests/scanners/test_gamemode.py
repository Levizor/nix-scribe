from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.programs.gamemode import gamemode
from nix_scribe.tools.eval import NixEvalResult

MOCK_GAMEMODE_INI = """\
; System-wide GameMode configuration
[general]
renice=10
softrealtime=auto
inhibit_screensaver=1

[gpu]
apply_gpu_optimisations=accept-responsibility
gpu_device=0
amd_performance_level=high

[custom]
start=notify-send 'GameMode: started'
end=notify-send 'GameMode: ended'

[filter]
; Empty section with only comments
"""


def test_gamemode_scanner_is_discovered() -> None:
    scanners = ScannerLoader().discover()
    assert "programs.gamemode" in scanners


def test_gamemode_empty_root(tmp_path: Path) -> None:
    assert gamemode.scan(SystemContext(tmp_path)) is None


def test_gamemode_binary_without_ini(tmp_path: Path) -> None:
    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "gamemoded").touch()

    mod = gamemode.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.settings == {}
    assert mod.resolve_claims() == {"gamemode"}

    cfg = emit_config(mod, source="programs.gamemode", prefix=mod.prefix)
    assert cfg.get(("programs", "gamemode", "enable")).value is True
    assert cfg.get(("programs", "gamemode", "settings")) is None


def test_gamemode_detected_via_limits_file(tmp_path: Path) -> None:
    limits_dir = tmp_path / "etc/security/limits.d"
    limits_dir.mkdir(parents=True)
    (limits_dir / "10-gamemode.conf").write_text("@gamemode - nice -10\n")

    mod = gamemode.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.resolve_claims() == {"gamemode"}


def test_gamemode_parses_ini_settings(tmp_path: Path) -> None:
    etc_dir = tmp_path / "etc"
    etc_dir.mkdir(parents=True)
    (etc_dir / "gamemode.ini").write_text(MOCK_GAMEMODE_INI, encoding="utf-8")

    mod = gamemode.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.settings == {
        "general": {
            "renice": 10,
            "softrealtime": "auto",
            "inhibit_screensaver": 1,
        },
        "gpu": {
            "apply_gpu_optimisations": "accept-responsibility",
            "gpu_device": 0,
            "amd_performance_level": "high",
        },
        "custom": {
            "start": "notify-send 'GameMode: started'",
            "end": "notify-send 'GameMode: ended'",
        },
    }


def test_gamemode_malformed_ini_still_enables(tmp_path: Path) -> None:
    etc_dir = tmp_path / "etc"
    etc_dir.mkdir(parents=True)
    (etc_dir / "gamemode.ini").write_text("not_a_section = 1\n", encoding="utf-8")

    mod = gamemode.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.settings == {}


@pytest.mark.nix_eval
def test_gamemode_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "gamemoded").touch()

    etc_dir = tmp_path / "etc"
    etc_dir.mkdir(parents=True)
    (etc_dir / "gamemode.ini").write_text(MOCK_GAMEMODE_INI, encoding="utf-8")

    mod = gamemode.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
