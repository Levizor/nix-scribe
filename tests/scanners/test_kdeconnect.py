from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.export import nix_raw
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.modules.nixos.networking.firewall import PortClaim
from nix_scribe.scanners.programs.kdeconnect import kdeconnect
from nix_scribe.tools.eval import NixEvalResult


def test_kdeconnect_scanner_is_discovered() -> None:
    scanners = ScannerLoader().discover()
    assert "programs.kdeconnect" in scanners


def test_kdeconnect_empty_root(tmp_path: Path) -> None:
    assert kdeconnect.scan(SystemContext(tmp_path)) is None


def test_kdeconnect_binary(tmp_path: Path) -> None:
    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "kdeconnect-cli").touch()

    mod = kdeconnect.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.package is None
    assert mod.resolve_claims() == {
        "kdePackages.kdeconnect-kde",
        PortClaim("tcp", 1714, 1764),
        PortClaim("udp", 1714, 1764),
    }

    cfg = emit_config(mod, source="programs.kdeconnect", prefix=mod.prefix)
    assert cfg.get(("programs", "kdeconnect", "enable")).value is True
    assert cfg.get(("programs", "kdeconnect", "package")) is None


def test_kdeconnect_autostart_entry(tmp_path: Path) -> None:
    autostart_dir = tmp_path / "etc/xdg/autostart"
    autostart_dir.mkdir(parents=True)
    (autostart_dir / "org.kde.kdeconnect.daemon.desktop").write_text(
        "[Desktop Entry]\nType=Application\nExec=/usr/bin/kdeconnectd\n"
    )

    mod = kdeconnect.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.package is None
    assert mod.resolve_claims() == {
        "kdePackages.kdeconnect-kde",
        PortClaim("tcp", 1714, 1764),
        PortClaim("udp", 1714, 1764),
    }


def test_kdeconnect_gsconnect_extension(tmp_path: Path) -> None:
    ext_dir = (
        tmp_path / "usr/share/gnome-shell/extensions/gsconnect@andyholmes.github.io"
    )
    ext_dir.mkdir(parents=True)

    mod = kdeconnect.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.package == nix_raw("pkgs.gnomeExtensions.gsconnect")
    assert mod.resolve_claims() == {
        "kdePackages.kdeconnect-kde",
        "gnomeExtensions.gsconnect",
        PortClaim("tcp", 1714, 1764),
        PortClaim("udp", 1714, 1764),
    }

    cfg = emit_config(mod, source="programs.kdeconnect", prefix=mod.prefix)
    assert cfg.get(("programs", "kdeconnect", "enable")).value is True
    pkg_rec = cfg.get(("programs", "kdeconnect", "package"))
    assert pkg_rec is not None
    assert pkg_rec.value == nix_raw("pkgs.gnomeExtensions.gsconnect")
    assert "pkgs" in pkg_rec.arguments


def test_kdeconnect_takes_precedence_over_gsconnect(tmp_path: Path) -> None:
    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "kdeconnectd").touch()

    ext_dir = (
        tmp_path / "usr/share/gnome-shell/extensions/gsconnect@andyholmes.github.io"
    )
    ext_dir.mkdir(parents=True)

    mod = kdeconnect.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.package is None


@pytest.mark.nix_eval
def test_kdeconnect_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "kdeconnect-cli").touch()

    mod = kdeconnect.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok


@pytest.mark.nix_eval
def test_kdeconnect_gsconnect_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    ext_dir = (
        tmp_path / "usr/share/gnome-shell/extensions/gsconnect@andyholmes.github.io"
    )
    ext_dir.mkdir(parents=True)

    mod = kdeconnect.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
