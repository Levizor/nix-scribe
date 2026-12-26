from pathlib import Path

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.systemctl import Systemctl


def test_vendor_unit_alias_symlink_does_not_enable_unit(tmp_path: Path) -> None:
    vendor_dir = tmp_path / "lib" / "systemd" / "system"
    vendor_dir.mkdir(parents=True)
    (vendor_dir / "gdm.service").write_text("[Unit]\nDescription=GDM\n")
    (vendor_dir / "gdm3.service").symlink_to("gdm.service")

    systemctl = Systemctl(SystemContext(tmp_path))
    assert systemctl.exists("gdm.service") is True
    assert systemctl.is_enabled("gdm.service") is False


def test_etc_alias_symlink_enables_unit(tmp_path: Path) -> None:
    vendor_dir = tmp_path / "lib" / "systemd" / "system"
    vendor_dir.mkdir(parents=True)
    (vendor_dir / "cosmic-greeter.service").write_text("[Unit]\nDescription=COSMIC\n")
    etc_dir = tmp_path / "etc" / "systemd" / "system"
    etc_dir.mkdir(parents=True)
    (etc_dir / "display-manager.service").symlink_to(
        "/lib/systemd/system/cosmic-greeter.service"
    )

    systemctl = Systemctl(SystemContext(tmp_path))
    assert systemctl.is_enabled("cosmic-greeter.service") is True
