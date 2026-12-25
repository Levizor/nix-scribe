from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.programs.gamescope import gamescope
from nix_scribe.tools.eval import NixEvalResult


def test_gamescope_scanner_discovered() -> None:
    assert "programs.gamescope" in ScannerLoader().discover()


def test_gamescope_scanner_empty(tmp_path: Path) -> None:
    assert gamescope.scan(SystemContext(tmp_path)) is None


def test_gamescope_scanner_installed(tmp_path: Path) -> None:
    bin_dir = tmp_path / "usr" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "gamescope").write_text("", encoding="utf-8")

    mod = gamescope.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.enableWsi is None
    assert mod.resolve_claims() == {"gamescope"}

    cfg = emit_config(mod, source="programs.gamescope", prefix=mod.prefix)
    assert cfg.get(("programs", "gamescope", "enable")).value is True
    assert cfg.get(("programs", "gamescope", "enableWsi")) is None


@pytest.mark.parametrize(
    "wsi_path",
    [
        "usr/share/vulkan/implicit_layer.d/VkLayer_FROG_gamescope_wsi.json",
        "usr/share/vulkan/implicit_layer.d/VkLayer_FROG_gamescope_wsi.x86_64.json",
        "etc/vulkan/implicit_layer.d/VkLayer_FROG_gamescope_wsi.x86.json",
        "usr/lib/libVkLayer_FROG_gamescope_wsi.so",
        "usr/lib64/libVkLayer_FROG_gamescope_wsi.so",
        "usr/lib32/libVkLayer_FROG_gamescope_wsi.so",
        "usr/lib/x86_64-linux-gnu/libVkLayer_FROG_gamescope_wsi.so",
    ],
)
def test_gamescope_scanner_detects_wsi(tmp_path: Path, wsi_path: str) -> None:
    bin_dir = tmp_path / "usr" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "gamescope").write_text("", encoding="utf-8")

    wsi_file = tmp_path / wsi_path
    wsi_file.parent.mkdir(parents=True, exist_ok=True)
    wsi_file.write_text("", encoding="utf-8")

    mod = gamescope.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.enableWsi is True
    assert mod.resolve_claims() == {"gamescope", "gamescope-wsi"}

    cfg = emit_config(mod, source="programs.gamescope", prefix=mod.prefix)
    assert cfg.get(("programs", "gamescope", "enableWsi")).value is True


def test_gamescope_scanner_ignores_masked_wsi_manifest(tmp_path: Path) -> None:
    bin_dir = tmp_path / "usr" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "gamescope").write_text("", encoding="utf-8")

    layer_dir = tmp_path / "etc" / "vulkan" / "implicit_layer.d"
    layer_dir.mkdir(parents=True)
    (layer_dir / "VkLayer_FROG_gamescope_wsi.json").symlink_to("/dev/null")

    mod = gamescope.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enableWsi is None
    assert mod.resolve_claims() == {"gamescope"}


@pytest.mark.nix_eval
def test_gamescope_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    bin_dir = tmp_path / "usr" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "gamescope").write_text("", encoding="utf-8")

    layer_dir = tmp_path / "usr" / "share" / "vulkan" / "implicit_layer.d"
    layer_dir.mkdir(parents=True)
    (layer_dir / "VkLayer_FROG_gamescope_wsi.x86_64.json").write_text(
        "{}", encoding="utf-8"
    )

    mod = gamescope.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
