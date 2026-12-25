from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.hardware.steam_hardware import steam_hardware
from nix_scribe.tools.eval import NixEvalResult

SAMPLE_STEAM_INPUT_RULE = 'KERNEL=="uinput", SUBSYSTEM=="misc", TAG+="uaccess", OPTIONS+="static_node=uinput"\n'


def _write_rule(root: Path, directory: str, name: str) -> None:
    rules_dir = root / directory.lstrip("/")
    rules_dir.mkdir(parents=True, exist_ok=True)
    (rules_dir / name).write_text(SAMPLE_STEAM_INPUT_RULE, encoding="utf-8")


def test_steam_hardware_scanner_empty(tmp_path: Path) -> None:
    assert steam_hardware.scan(SystemContext(tmp_path)) is None


def test_steam_hardware_scanner_ignores_unrelated_rules(tmp_path: Path) -> None:
    _write_rule(tmp_path, "/usr/lib/udev/rules.d", "50-other-device.rules")
    assert steam_hardware.scan(SystemContext(tmp_path)) is None


@pytest.mark.parametrize(
    ("directory", "filename"),
    [
        ("/usr/lib/udev/rules.d", "60-steam-input.rules"),
        ("/usr/lib/udev/rules.d", "60-steam-vr.rules"),
        ("/lib/udev/rules.d", "60-steam-input.rules"),
        ("/etc/udev/rules.d", "60-steam-input.rules"),
        ("/etc/udev/rules.d", "60-steam-vr.rules"),
    ],
)
def test_steam_hardware_scanner_detects_rules(
    tmp_path: Path,
    directory: str,
    filename: str,
) -> None:
    _write_rule(tmp_path, directory, filename)

    mod = steam_hardware.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.resolve_claims() == {"steam-devices-udev-rules"}

    cfg = emit_config(mod, source="hardware.steam-hardware", prefix=mod.prefix)
    assert cfg.get(("hardware", "steam-hardware", "enable")).value is True


def test_steam_hardware_scanner_respects_etc_mask(tmp_path: Path) -> None:
    _write_rule(tmp_path, "/usr/lib/udev/rules.d", "60-steam-input.rules")
    etc_dir = tmp_path / "etc" / "udev" / "rules.d"
    etc_dir.mkdir(parents=True)
    (etc_dir / "60-steam-input.rules").symlink_to("/dev/null")

    assert steam_hardware.scan(SystemContext(tmp_path)) is None


def test_steam_hardware_scanner_partial_mask_keeps_enabled(tmp_path: Path) -> None:
    _write_rule(tmp_path, "/usr/lib/udev/rules.d", "60-steam-input.rules")
    _write_rule(tmp_path, "/usr/lib/udev/rules.d", "60-steam-vr.rules")
    etc_dir = tmp_path / "etc" / "udev" / "rules.d"
    etc_dir.mkdir(parents=True)
    (etc_dir / "60-steam-input.rules").symlink_to("/dev/null")

    mod = steam_hardware.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True


def test_steam_hardware_scanner_discovered_by_loader() -> None:
    scanners = ScannerLoader().discover()
    assert "hardware.steam-hardware" in scanners


@pytest.mark.nix_eval
def test_steam_hardware_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _write_rule(tmp_path, "/usr/lib/udev/rules.d", "60-steam-input.rules")

    mod = steam_hardware.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
