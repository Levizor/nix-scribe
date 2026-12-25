from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.export.expr import nix_raw, nix_with_expr
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.programs.obs_studio import obs_studio
from nix_scribe.tools.eval import NixEvalResult


def test_obs_studio_scanner_is_discovered() -> None:
    assert "programs.obs_studio" in ScannerLoader().discover()


def test_obs_studio_empty_root(tmp_path: Path) -> None:
    assert obs_studio.scan(SystemContext(tmp_path)) is None


def test_obs_studio_v4l2loopback_without_obs(tmp_path: Path) -> None:
    modules_dir = tmp_path / "etc/modules-load.d"
    modules_dir.mkdir(parents=True)
    (modules_dir / "v4l2loopback.conf").write_text("v4l2loopback\n", encoding="utf-8")

    assert obs_studio.scan(SystemContext(tmp_path)) is None


def test_obs_studio_binary_only(tmp_path: Path) -> None:
    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "obs").touch()

    mod = obs_studio.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.enableVirtualCamera is None
    assert mod.plugins is None
    assert mod.resolve_claims() == {"obs-studio"}

    cfg = emit_config(mod, source="programs.obs_studio", prefix=mod.prefix)
    assert cfg.get(("programs", "obs-studio", "enable")).value is True
    assert cfg.get(("programs", "obs-studio", "enableVirtualCamera")) is None
    assert cfg.get(("programs", "obs-studio", "plugins")) is None


def test_obs_studio_virtual_camera_from_modules_load_d(tmp_path: Path) -> None:
    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "obs").touch()

    modules_dir = tmp_path / "etc/modules-load.d"
    modules_dir.mkdir(parents=True)
    (modules_dir / "obs.conf").write_text(
        "# Virtual camera\nv4l2loopback\n",
        encoding="utf-8",
    )

    mod = obs_studio.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.enableVirtualCamera is True
    assert mod.resolve_claims() == {"obs-studio"}

    cfg = emit_config(mod, source="programs.obs_studio", prefix=mod.prefix)
    assert cfg.get(("programs", "obs-studio", "enable")).value is True
    assert cfg.get(("programs", "obs-studio", "enableVirtualCamera")).value is True


def test_obs_studio_virtual_camera_from_etc_modules(tmp_path: Path) -> None:
    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "obs").touch()

    etc_dir = tmp_path / "etc"
    etc_dir.mkdir(parents=True)
    (etc_dir / "modules").write_text("v4l2loopback\n", encoding="utf-8")

    mod = obs_studio.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.enableVirtualCamera is True


def test_obs_studio_commented_v4l2loopback_ignored(tmp_path: Path) -> None:
    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "obs").touch()

    modules_dir = tmp_path / "etc/modules-load.d"
    modules_dir.mkdir(parents=True)
    (modules_dir / "v4l2loopback.conf").write_text(
        "# v4l2loopback\n; v4l2loopback\nsnd_aloop\n",
        encoding="utf-8",
    )

    mod = obs_studio.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.enableVirtualCamera is None


def test_obs_studio_plugins_detection_and_claims(tmp_path: Path) -> None:
    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "obs").touch()

    arch_dir = tmp_path / "usr/lib/obs-plugins"
    arch_dir.mkdir(parents=True)
    (arch_dir / "wlrobs.so").touch()
    (arch_dir / "linux-vkcapture.so").touch()
    (arch_dir / "obs-websocket.so").touch()
    (arch_dir / "unknown-plugin.so").touch()
    (arch_dir / "not-a-library.txt").touch()

    fedora_dir = tmp_path / "usr/lib64/obs-plugins"
    fedora_dir.mkdir(parents=True)
    (fedora_dir / "obs-vaapi.so").touch()
    (fedora_dir / "obs-ndi.so").touch()

    ubuntu_dir = tmp_path / "usr/lib/x86_64-linux-gnu/obs-plugins"
    ubuntu_dir.mkdir(parents=True)
    (ubuntu_dir / "linux-pipewire-audio.so").touch()

    share_dir = tmp_path / "usr/share/obs/obs-plugins"
    (share_dir / "distroav").mkdir(parents=True)
    (share_dir / "obs-vkcapture").mkdir(parents=True)
    (share_dir / "obs-move-transition").mkdir(parents=True)

    mod = obs_studio.scan(SystemContext(tmp_path))
    assert mod is not None
    expected_plugins = nix_with_expr(
        "pkgs.obs-studio-plugins",
        [
            nix_raw("distroav"),
            nix_raw("obs-move-transition"),
            nix_raw("obs-pipewire-audio-capture"),
            nix_raw("obs-vaapi"),
            nix_raw("obs-vkcapture"),
            nix_raw("wlrobs"),
        ],
    )
    assert mod.plugins == expected_plugins
    assert mod.resolve_claims() == {
        "obs-studio",
        "obs-studio-plugins.distroav",
        "obs-studio-plugins.obs-move-transition",
        "obs-studio-plugins.obs-pipewire-audio-capture",
        "obs-studio-plugins.obs-vaapi",
        "obs-studio-plugins.obs-vkcapture",
        "obs-studio-plugins.wlrobs",
    }

    cfg = emit_config(mod, source="programs.obs_studio", prefix=mod.prefix)
    assert cfg.get(("programs", "obs-studio", "plugins")).value == expected_plugins


@pytest.mark.nix_eval
def test_obs_studio_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "obs").touch()

    modules_dir = tmp_path / "etc/modules-load.d"
    modules_dir.mkdir(parents=True)
    (modules_dir / "v4l2loopback.conf").write_text("v4l2loopback\n", encoding="utf-8")

    plugin_dir = tmp_path / "usr/lib/obs-plugins"
    plugin_dir.mkdir(parents=True)
    (plugin_dir / "wlrobs.so").touch()
    (plugin_dir / "linux-vkcapture.so").touch()
    (plugin_dir / "linux-pipewire-audio.so").touch()
    (plugin_dir / "obs-vaapi.so").touch()

    mod = obs_studio.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
