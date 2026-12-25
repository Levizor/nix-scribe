from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.services.gnome.gnome_keyring import gnome_keyring
from nix_scribe.tools.eval import NixEvalResult


def test_gnome_keyring_scanner_is_discovered() -> None:
    scanners = ScannerLoader().discover()
    assert "services.gnome.gnome-keyring" in scanners


def test_gnome_keyring_empty_returns_none(tmp_path: Path) -> None:
    assert gnome_keyring.scan(SystemContext(tmp_path)) is None


def test_gnome_keyring_detected_via_binary(tmp_path: Path) -> None:
    binary = tmp_path / "usr/bin/gnome-keyring-daemon"
    binary.parent.mkdir(parents=True)
    binary.write_text("", encoding="utf-8")

    mod = gnome_keyring.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.resolve_claims() == {"gnome-keyring"}

    cfg = emit_config(mod, source="services.gnome.gnome-keyring", prefix=mod.prefix)
    assert cfg.get(("services", "gnome", "gnome-keyring", "enable")).value is True


@pytest.mark.parametrize(
    "unit_name",
    [
        "gnome-keyring-daemon.service",
        "gnome-keyring-daemon.socket",
    ],
)
def test_gnome_keyring_detected_via_user_units(tmp_path: Path, unit_name: str) -> None:
    unit_dir = tmp_path / "usr/lib/systemd/user"
    unit_dir.mkdir(parents=True)
    (unit_dir / unit_name).write_text(
        f"[Unit]\nDescription={unit_name}\n", encoding="utf-8"
    )

    mod = gnome_keyring.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.resolve_claims() == {"gnome-keyring"}


@pytest.mark.parametrize(
    "autostart_path",
    [
        "etc/xdg/autostart/gnome-keyring-secrets.desktop",
        "etc/xdg/autostart/gnome-keyring-pkcs11.desktop",
        "etc/xdg/autostart/gnome-keyring-ssh.desktop",
    ],
)
def test_gnome_keyring_detected_via_xdg_autostart(
    tmp_path: Path, autostart_path: str
) -> None:
    desktop_file = tmp_path / autostart_path
    desktop_file.parent.mkdir(parents=True)
    desktop_file.write_text(
        "[Desktop Entry]\nType=Application\nExec=/usr/bin/gnome-keyring-daemon\n",
        encoding="utf-8",
    )

    mod = gnome_keyring.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.resolve_claims() == {"gnome-keyring"}


@pytest.mark.parametrize(
    "unit_name",
    [
        "gnome-keyring-daemon.service",
        "gnome-keyring-daemon.socket",
    ],
)
def test_gnome_keyring_masked_user_unit_returns_none(
    tmp_path: Path, unit_name: str
) -> None:
    binary = tmp_path / "usr/bin/gnome-keyring-daemon"
    binary.parent.mkdir(parents=True)
    binary.write_text("", encoding="utf-8")

    user_dir = tmp_path / "etc/systemd/user"
    user_dir.mkdir(parents=True)
    (user_dir / unit_name).symlink_to("/dev/null")

    assert gnome_keyring.scan(SystemContext(tmp_path)) is None


@pytest.mark.nix_eval
def test_gnome_keyring_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    binary = tmp_path / "usr/bin/gnome-keyring-daemon"
    binary.parent.mkdir(parents=True)
    binary.write_text("", encoding="utf-8")

    mod = gnome_keyring.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
