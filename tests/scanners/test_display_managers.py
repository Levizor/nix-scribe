from nix_scribe.export import SystemConfiguration
from nix_scribe.lib.context import SystemContext
from nix_scribe.modules.nixos.services.displayManager.cosmic_greeter import (
    CosmicGreeter,
)
from nix_scribe.modules.nixos.services.displayManager.gdm import Gdm
from nix_scribe.modules.nixos.services.displayManager.plasma_login_manager import (
    PlasmaLoginManager,
)
from nix_scribe.modules.nixos.services.displayManager.sddm import Sddm
from nix_scribe.scanners.services.displayManager.cosmic_greeter import (
    cosmic_greeter,
)
from nix_scribe.scanners.services.displayManager.gdm import gdm
from nix_scribe.scanners.services.displayManager.plasma_login_manager import (
    plasma_login_manager,
)
from nix_scribe.scanners.services.displayManager.sddm import sddm


def test_cosmic_greeter_scanner(tmp_path, monkeypatch):
    context = SystemContext(tmp_path)
    monkeypatch.setattr(context.systemctl, "is_enabled", lambda _: False)
    assert cosmic_greeter.scan(context) is None

    monkeypatch.setattr(
        context.systemctl,
        "is_enabled",
        lambda unit: unit == "cosmic-greeter-daemon",
    )
    mod = cosmic_greeter.scan(context)
    assert isinstance(mod, CosmicGreeter)
    assert mod.enable is True
    assert mod.resolve_claims() == {"cosmic-greeter"}

    cfg = mod.to_config()
    assert isinstance(cfg, SystemConfiguration)
    assert (
        cfg.get(("services", "displayManager", "cosmic-greeter", "enable")).value
        is True
    )


def test_gdm_scanner_disabled(tmp_path, monkeypatch):
    context = SystemContext(tmp_path)
    monkeypatch.setattr(context.systemctl, "is_enabled", lambda _: False)
    assert gdm.scan(context) is None


def test_gdm_scanner_configured(tmp_path, monkeypatch):
    custom_conf = (
        "[daemon]\n"
        "WaylandEnable=false\n"
        "TimedLoginDelay=15\n"
        "AutomaticLoginEnable=true\n"
        "[debug]\n"
        "Enable=true\n"
        "[security]\n"
        "DisallowTCP=true\n"
    )
    gdm_dir = tmp_path / "etc/gdm"
    gdm_dir.mkdir(parents=True)
    (gdm_dir / "custom.conf").write_text(custom_conf)

    context = SystemContext(tmp_path)
    monkeypatch.setattr(
        context.systemctl,
        "is_enabled",
        lambda unit: unit == "gdm",
    )

    mod = gdm.scan(context)
    assert isinstance(mod, Gdm)
    assert mod.enable is True
    assert mod.autoLogin_delay == 15
    assert mod.debug is True
    assert mod.settings == {
        "daemon": {"AutomaticLoginEnable": True},
        "security": {"DisallowTCP": True},
    }
    assert mod.resolve_claims() == {"gdm"}

    cfg = mod.to_config()
    assert cfg.get(("services", "displayManager", "gdm", "enable")).value is True
    assert (
        cfg.get(("services", "displayManager", "gdm", "autoLogin", "delay")).value == 15
    )
    assert cfg.get(("services", "displayManager", "gdm", "debug")).value is True
    assert (
        cfg.get(
            (
                "services",
                "displayManager",
                "gdm",
                "settings",
                "daemon",
                "AutomaticLoginEnable",
            )
        ).value
        is True
    )


def test_sddm_scanner_disabled(tmp_path, monkeypatch):
    context = SystemContext(tmp_path)
    monkeypatch.setattr(context.systemctl, "is_enabled", lambda _: False)
    assert sddm.scan(context) is None


def test_sddm_scanner_configured(tmp_path, monkeypatch):
    sddm_conf = (
        "[General]\n"
        "DisplayServer=wayland\n"
        "Numlock=on\n"
        "HaltCommand=/usr/bin/systemctl poweroff\n"
        "[Theme]\n"
        "Current=breeze\n"
        "CursorTheme=breeze_cursors\n"
    )
    etc_dir = tmp_path / "etc"
    etc_dir.mkdir(parents=True)
    (etc_dir / "sddm.conf").write_text(sddm_conf)

    context = SystemContext(tmp_path)
    monkeypatch.setattr(
        context.systemctl,
        "is_enabled",
        lambda unit: unit == "sddm",
    )

    mod = sddm.scan(context)
    assert isinstance(mod, Sddm)
    assert mod.enable is True
    assert mod.wayland_enable is True
    assert mod.autoNumlock is True
    assert mod.theme == "breeze"
    assert mod.settings == {
        "General": {"HaltCommand": "/usr/bin/systemctl poweroff"},
        "Theme": {"CursorTheme": "breeze_cursors"},
    }
    assert mod.resolve_claims() == {
        "kdePackages.sddm",
        "kdePackages.sddm-unwrapped",
    }

    cfg = mod.to_config()
    assert cfg.get(("services", "displayManager", "sddm", "enable")).value is True
    assert (
        cfg.get(("services", "displayManager", "sddm", "wayland", "enable")).value
        is True
    )
    assert cfg.get(("services", "displayManager", "sddm", "autoNumlock")).value is True
    assert cfg.get(("services", "displayManager", "sddm", "theme")).value == "breeze"
    assert (
        cfg.get(
            ("services", "displayManager", "sddm", "settings", "Theme", "CursorTheme")
        ).value
        == "breeze_cursors"
    )


def test_plasma_login_manager_scanner_disabled(tmp_path, monkeypatch):
    context = SystemContext(tmp_path)
    monkeypatch.setattr(context.systemctl, "is_enabled", lambda _: False)
    assert plasma_login_manager.scan(context) is None


def test_plasma_login_manager_scanner_configured(tmp_path, monkeypatch):
    plasma_conf = "[General]\nTheme=default\n[Autologin]\nSession=plasma\n"
    etc_dir = tmp_path / "etc"
    etc_dir.mkdir(parents=True, exist_ok=True)
    (etc_dir / "plasmalogin.conf").write_text(plasma_conf)

    context = SystemContext(tmp_path)
    monkeypatch.setattr(
        context.systemctl,
        "is_enabled",
        lambda unit: unit == "plasmalogin",
    )

    mod = plasma_login_manager.scan(context)
    assert isinstance(mod, PlasmaLoginManager)
    assert mod.enable is True
    assert mod.settings == {
        "General": {"Theme": "default"},
        "Autologin": {"Session": "plasma"},
    }
    assert mod.defaultSession == "plasma"
    assert mod.resolve_claims() == {"kdePackages.plasma-login-manager"}

    cfg = mod.to_config()
    assert (
        cfg.get(("services", "displayManager", "plasma-login-manager", "enable")).value
        is True
    )
    assert cfg.get(("services", "displayManager", "defaultSession")).value == "plasma"
    assert (
        cfg.get(
            (
                "services",
                "displayManager",
                "plasma-login-manager",
                "settings",
                "General",
                "Theme",
            )
        ).value
        == "default"
    )
