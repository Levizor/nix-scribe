from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.export import SystemConfiguration
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.services.flatpak import flatpak
from nix_scribe.scanners.xdg.portal import portal
from nix_scribe.tools.eval import NixEvalResult


def test_flatpak_scanner_is_discovered() -> None:
    scanners = ScannerLoader().discover()
    assert "services.flatpak" in scanners


def test_flatpak_empty_binary_and_state_dir(tmp_path: Path) -> None:
    assert flatpak.scan(SystemContext(tmp_path)) is None

    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "flatpak").touch()

    mod = flatpak.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.resolve_claims() == {"flatpak"}

    cfg = emit_config(mod, source="services.flatpak", prefix=mod.prefix)
    assert cfg.get(("services", "flatpak", "enable")).value is True


def test_flatpak_detected_via_var_lib_dir(tmp_path: Path) -> None:
    (tmp_path / "var/lib/flatpak").mkdir(parents=True)

    mod = flatpak.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.resolve_claims() == {"flatpak"}


@pytest.mark.nix_eval
def test_flatpak_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "flatpak").touch()

    portals_dir = tmp_path / "usr/share/xdg-desktop-portal/portals"
    portals_dir.mkdir(parents=True)
    (portals_dir / "gtk.portal").write_text("[portal]\n", encoding="utf-8")

    context = SystemContext(tmp_path)
    merged = SystemConfiguration()
    for scanner_name, scanner in (
        ("services.flatpak", flatpak),
        ("xdg.portal", portal),
    ):
        mod = scanner.scan(context)
        assert mod is not None
        merged.merge(emit_config(mod, source=scanner_name, prefix=mod.prefix))

    assert assert_nix_evaluates(merged).ok
