from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.export.expr import nix_raw
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.scanners.programs.wireshark import wireshark
from nix_scribe.tools.eval import NixEvalResult


def _touch_bin(root: Path, name: str, mode: int = 0o755) -> Path:
    bin_path = root / "usr" / "bin" / name
    bin_path.parent.mkdir(parents=True, exist_ok=True)
    bin_path.write_text("", encoding="utf-8")
    bin_path.chmod(mode)
    return bin_path


def _write_group(root: Path, content: str) -> None:
    group_path = root / "etc" / "group"
    group_path.parent.mkdir(parents=True, exist_ok=True)
    group_path.write_text(content, encoding="utf-8")


def _write_udev_rule(root: Path, rel_dir: str, filename: str, content: str) -> Path:
    rule_path = root / rel_dir / filename
    rule_path.parent.mkdir(parents=True, exist_ok=True)
    rule_path.write_text(content, encoding="utf-8")
    return rule_path


def test_wireshark_scanner_empty(tmp_path: Path) -> None:
    assert wireshark.scan(SystemContext(tmp_path)) is None


def test_wireshark_scanner_cli_with_group(tmp_path: Path) -> None:
    _touch_bin(tmp_path, "tshark")
    _touch_bin(tmp_path, "dumpcap")
    _write_group(tmp_path, "root:x:0:\nwireshark:x:987:alice\n")

    mod = wireshark.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.package is None
    assert mod.dumpcap_enable is True
    assert mod.usbmon_enable is False
    assert mod.resolve_claims() == {"wireshark-cli"}

    cfg = emit_config(mod, source="programs.wireshark", prefix=mod.prefix)
    assert cfg.get(("programs", "wireshark", "enable")).value is True
    assert cfg.get(("programs", "wireshark", "dumpcap", "enable")).value is True
    assert cfg.get(("programs", "wireshark", "usbmon", "enable")).value is False
    assert cfg.get(("programs", "wireshark", "package")) is None


def test_wireshark_scanner_cli_without_group(tmp_path: Path) -> None:
    _touch_bin(tmp_path, "dumpcap")
    _write_group(tmp_path, "root:x:0:\n")

    mod = wireshark.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.dumpcap_enable is False
    assert mod.usbmon_enable is False


def test_wireshark_scanner_gui_and_setuid_dumpcap(tmp_path: Path) -> None:
    _touch_bin(tmp_path, "wireshark")
    _touch_bin(tmp_path, "dumpcap", mode=0o4750)

    mod = wireshark.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.package == nix_raw("pkgs.wireshark")
    assert mod.dumpcap_enable is True
    assert mod.resolve_claims() == {"wireshark-cli", "wireshark"}

    cfg = emit_config(mod, source="programs.wireshark", prefix=mod.prefix)
    assert cfg.get(("programs", "wireshark", "package")).value == nix_raw(
        "pkgs.wireshark"
    )
    assert "pkgs" in cfg.get(("programs", "wireshark", "package")).arguments


def test_wireshark_scanner_usbmon_udev_rule(tmp_path: Path) -> None:
    _touch_bin(tmp_path, "tshark")
    _write_udev_rule(
        tmp_path,
        "usr/lib/udev/rules.d",
        "85-wireshark-usbmon.rules",
        'SUBSYSTEM=="usbmon", MODE="0640", GROUP="wireshark"\n',
    )

    mod = wireshark.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.usbmon_enable is True


def test_wireshark_scanner_usbmon_udev_rule_masked(tmp_path: Path) -> None:
    _touch_bin(tmp_path, "tshark")
    _write_udev_rule(
        tmp_path,
        "usr/lib/udev/rules.d",
        "85-wireshark-usbmon.rules",
        'SUBSYSTEM=="usbmon", MODE="0640", GROUP="wireshark"\n',
    )
    etc_rules = tmp_path / "etc" / "udev" / "rules.d"
    etc_rules.mkdir(parents=True)
    (etc_rules / "85-wireshark-usbmon.rules").symlink_to("/dev/null")

    mod = wireshark.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.usbmon_enable is False


@pytest.mark.nix_eval
def test_wireshark_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _touch_bin(tmp_path, "wireshark")
    _touch_bin(tmp_path, "dumpcap")
    _write_group(tmp_path, "wireshark:x:987:alice\n")
    _write_udev_rule(
        tmp_path,
        "etc/udev/rules.d",
        "85-wireshark-usbmon.rules",
        'SUBSYSTEM=="usbmon", MODE="0640", GROUP="wireshark"\n',
    )

    mod = wireshark.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
