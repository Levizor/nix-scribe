from collections.abc import Callable
from pathlib import Path

import pytest
from nix_scribe_tools.eval import NixEvalResult

from nix_scribe.export import nix_raw, nix_with_expr
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.hardware.sane import sane

DEFAULT_NET_CONF = """\
# This is the net backend config file.
# connect_timeout = 60
# localhost
"""

ACTIVE_NET_CONF = """\
# This is the net backend config file.
connect_timeout = 10
192.168.0.16
scanner.lan
"""


def _enable_unit(root: Path, unit: str, wants: str = "sockets.target.wants") -> None:
    unit_dir = root / "usr" / "lib" / "systemd" / "system"
    unit_dir.mkdir(parents=True, exist_ok=True)
    (unit_dir / unit).write_text("[Unit]\nDescription=saned\n", encoding="utf-8")

    wants_dir = root / "etc" / "systemd" / "system" / wants
    wants_dir.mkdir(parents=True, exist_ok=True)
    (wants_dir / unit).symlink_to(f"/usr/lib/systemd/system/{unit}")


def _create_bin(root: Path, name: str) -> None:
    bin_dir = root / "usr" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    path = bin_dir / name
    path.write_text("#!/bin/sh\n", encoding="utf-8")
    path.chmod(0o755)


def test_sane_scanner_discovered() -> None:
    scanners = ScannerLoader().discover()
    assert "hardware.sane" in scanners


def test_sane_scanner_empty(tmp_path: Path) -> None:
    assert sane.scan(SystemContext(tmp_path)) is None


def test_sane_scanner_saned_socket_only(tmp_path: Path) -> None:
    _enable_unit(tmp_path, "saned.socket")

    mod = sane.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert not mod.is_configured("extraBackends")
    assert not mod.is_configured("netConf")
    assert mod.resolve_claims() == {"sane-backends"}


def test_sane_scanner_scanimage_and_default_net_conf(tmp_path: Path) -> None:
    _create_bin(tmp_path, "scanimage")
    sane_dir = tmp_path / "etc" / "sane.d"
    sane_dir.mkdir(parents=True)
    (sane_dir / "dll.conf").write_text("#epson\nnet\n", encoding="utf-8")
    (sane_dir / "net.conf").write_text(DEFAULT_NET_CONF, encoding="utf-8")

    mod = sane.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert not mod.is_configured("netConf")
    assert not mod.is_configured("extraBackends")
    assert mod.resolve_claims() == {"sane-backends"}


def test_sane_scanner_net_conf_and_airscan(tmp_path: Path) -> None:
    sane_dir = tmp_path / "etc" / "sane.d"
    dll_d = sane_dir / "dll.d"
    dll_d.mkdir(parents=True)
    (sane_dir / "net.conf").write_text(ACTIVE_NET_CONF, encoding="utf-8")
    (dll_d / "airscan").write_text("airscan\n", encoding="utf-8")

    mod = sane.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.netConf == "connect_timeout = 10\n192.168.0.16\nscanner.lan"
    assert mod.extraBackends == nix_with_expr("pkgs", [nix_raw("sane-airscan")])
    assert mod.resolve_claims() == {"sane-backends", "sane-airscan"}

    cfg = emit_config(mod, source="hardware.sane", prefix=mod.prefix)
    assert cfg.get(("hardware", "sane", "enable")).value is True
    assert (
        cfg.get(("hardware", "sane", "netConf")).value
        == "connect_timeout = 10\n192.168.0.16\nscanner.lan"
    )
    assert cfg.get(("hardware", "sane", "extraBackends")).value == nix_with_expr(
        "pkgs", [nix_raw("sane-airscan")]
    )


def test_sane_scanner_airscan_binary_only(tmp_path: Path) -> None:
    _create_bin(tmp_path, "airscan-discover")

    mod = sane.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.extraBackends == nix_with_expr("pkgs", [nix_raw("sane-airscan")])
    assert mod.resolve_claims() == {"sane-backends", "sane-airscan"}


def test_sane_scanner_preserves_numeric_net_conf_line(tmp_path: Path) -> None:
    sane_dir = tmp_path / "etc" / "sane.d"
    sane_dir.mkdir(parents=True)
    (sane_dir / "net.conf").write_text("12345\nscanner.lan\n", encoding="utf-8")

    mod = sane.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.netConf == "12345\nscanner.lan"


@pytest.mark.nix_eval
def test_sane_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _enable_unit(tmp_path, "saned.socket")
    _create_bin(tmp_path, "airscan-discover")
    sane_dir = tmp_path / "etc" / "sane.d"
    sane_dir.mkdir(parents=True)
    (sane_dir / "net.conf").write_text(ACTIVE_NET_CONF, encoding="utf-8")

    mod = sane.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
