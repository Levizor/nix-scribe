from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.services.earlyoom import earlyoom
from nix_scribe.tools.eval import NixEvalResult


def _enable_earlyoom_unit(root: Path) -> None:
    unit_dir = root / "usr" / "lib" / "systemd" / "system"
    unit_dir.mkdir(parents=True, exist_ok=True)
    unit_file = unit_dir / "earlyoom.service"
    unit_file.write_text("[Unit]\nDescription=Early OOM Daemon\n", encoding="utf-8")

    wants_dir = root / "etc" / "systemd" / "system" / "multi-user.target.wants"
    wants_dir.mkdir(parents=True, exist_ok=True)
    (wants_dir / "earlyoom.service").symlink_to(
        "/usr/lib/systemd/system/earlyoom.service"
    )


def _write_config(root: Path, content: str) -> None:
    default_dir = root / "etc" / "default"
    default_dir.mkdir(parents=True, exist_ok=True)
    (default_dir / "earlyoom").write_text(content, encoding="utf-8")


def test_earlyoom_scanner_discovered() -> None:
    scanners = ScannerLoader().discover()
    assert "services.earlyoom" in scanners


def test_earlyoom_scanner_empty(tmp_path: Path) -> None:
    assert earlyoom.scan(SystemContext(tmp_path)) is None


def test_earlyoom_scanner_config_without_enabled_unit(tmp_path: Path) -> None:
    _write_config(tmp_path, 'EARLYOOM_ARGS="-r 3600 -m 5"\n')
    assert earlyoom.scan(SystemContext(tmp_path)) is None


def test_earlyoom_scanner_enabled_without_config(tmp_path: Path) -> None:
    _enable_earlyoom_unit(tmp_path)
    mod = earlyoom.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.freeMemThreshold is None
    assert mod.extraArgs == []
    assert mod.resolve_claims() == {"earlyoom"}


def test_earlyoom_scanner_maps_ubuntu_default(tmp_path: Path) -> None:
    _enable_earlyoom_unit(tmp_path)
    _write_config(tmp_path, 'EARLYOOM_ARGS="-r 3600"\n')

    mod = earlyoom.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.reportInterval == 3600
    assert mod.extraArgs == []


def test_earlyoom_scanner_maps_arch_default(tmp_path: Path) -> None:
    _enable_earlyoom_unit(tmp_path)
    _write_config(
        tmp_path,
        """EARLYOOM_ARGS="-r 3600 -n --avoid '(^|/)(init|systemd|Xorg|sshd)$'"\n""",
    )

    mod = earlyoom.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.reportInterval == 3600
    assert mod.enableNotifications is True
    assert mod.extraArgs == ["--avoid", "(^|/)(init|systemd|Xorg|sshd)$"]


def test_earlyoom_scanner_maps_fedora_default(tmp_path: Path) -> None:
    _enable_earlyoom_unit(tmp_path)
    _write_config(
        tmp_path,
        """EARLYOOM_ARGS="-r 0 -m 4 -M 409600 --prefer '^(Web Content|Isolated Web Co)$' --avoid '^(systemd|sshd)$'"\n""",
    )

    mod = earlyoom.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.reportInterval == 0
    assert mod.freeMemThreshold == 4
    assert mod.freeMemKillThreshold is None
    assert mod.extraArgs == [
        "-M",
        "409600",
        "--prefer",
        "^(Web Content|Isolated Web Co)$",
        "--avoid",
        "^(systemd|sshd)$",
    ]


def test_earlyoom_scanner_maps_thresholds_and_flags(tmp_path: Path) -> None:
    _enable_earlyoom_unit(tmp_path)
    _write_config(tmp_path, 'EARLYOOM_ARGS="-m 15,5 -s20,10 -dn -r60 -g"\n')

    mod = earlyoom.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.freeMemThreshold == 15
    assert mod.freeMemKillThreshold == 5
    assert mod.freeSwapThreshold == 20
    assert mod.freeSwapKillThreshold == 10
    assert mod.enableDebugInfo is True
    assert mod.enableNotifications is True
    assert mod.reportInterval == 60
    assert mod.extraArgs == ["-g"]

    cfg = emit_config(mod, source="services.earlyoom", prefix=mod.prefix)
    assert cfg.get(("services", "earlyoom", "enable")).value is True
    assert cfg.get(("services", "earlyoom", "freeMemThreshold")).value == 15
    assert cfg.get(("services", "earlyoom", "freeMemKillThreshold")).value == 5
    assert cfg.get(("services", "earlyoom", "freeSwapThreshold")).value == 20
    assert cfg.get(("services", "earlyoom", "freeSwapKillThreshold")).value == 10
    assert cfg.get(("services", "earlyoom", "enableDebugInfo")).value is True
    assert cfg.get(("services", "earlyoom", "enableNotifications")).value is True
    assert cfg.get(("services", "earlyoom", "reportInterval")).value == 60
    assert cfg.get(("services", "earlyoom", "extraArgs")).value == ["-g"]


def test_earlyoom_scanner_passes_invalid_thresholds_to_extra_args(
    tmp_path: Path,
) -> None:
    _enable_earlyoom_unit(tmp_path)
    _write_config(tmp_path, 'EARLYOOM_ARGS="-m 0 -s 101,5 -r abc -m"\n')

    mod = earlyoom.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.freeMemThreshold is None
    assert mod.freeSwapThreshold is None
    assert mod.reportInterval is None
    assert mod.extraArgs == ["-m", "0", "-s", "101,5", "-r", "abc", "-m"]


def test_earlyoom_scanner_handles_malformed_quotes(tmp_path: Path) -> None:
    _enable_earlyoom_unit(tmp_path)
    _write_config(tmp_path, 'EARLYOOM_ARGS="-m 5 --avoid \'unterminated"\n')

    mod = earlyoom.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.freeMemThreshold is None
    assert mod.extraArgs == []


@pytest.mark.nix_eval
def test_earlyoom_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _enable_earlyoom_unit(tmp_path)
    _write_config(
        tmp_path,
        """EARLYOOM_ARGS="-r 60 -m 15,5 -s 20,10 -d -n -g --avoid '(^|/)(init|systemd|sshd)$'"\n""",
    )

    mod = earlyoom.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
