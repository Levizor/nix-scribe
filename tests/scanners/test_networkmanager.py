import pytest

from nix_scribe.export.defaults import DefaultsMode, filter_defaults
from nix_scribe.lib.context import SystemContext
from nix_scribe.modules.nixos.networking.networkmanager import NetworkManager
from nix_scribe.scanners.networking.networkmanager import networkmanager

MOCK_NM_CONF = """
[main]
dns=dnsmasq
dhcp=dhclient
plugins=keyfile,ifcfg-rh

[connection]
wifi.powersave=2

[device]
wifi.scan-rand-mac-address=no
wifi.backend=iwd
"""

MOCK_NM_CONF_D_EXTRA = """
[main]
dns=none
"""


@pytest.fixture
def nm_test_root(tmp_path):
    nm_dir = tmp_path / "etc/NetworkManager"
    conf_d = nm_dir / "conf.d"

    nm_dir.mkdir(parents=True)
    conf_d.mkdir()

    (nm_dir / "NetworkManager.conf").write_text(MOCK_NM_CONF)
    (conf_d / "extra.conf").write_text(MOCK_NM_CONF_D_EXTRA)

    return tmp_path


def test_networkmanager_scanner_disabled(nm_test_root, monkeypatch):
    context = SystemContext(nm_test_root)
    monkeypatch.setattr(context.systemctl, "is_enabled", lambda _: False)
    assert networkmanager.scan(context) is None


def test_networkmanager_scanner(nm_test_root, monkeypatch):
    context = SystemContext(nm_test_root)

    monkeypatch.setattr(
        context.systemctl, "is_enabled", lambda x: x == "NetworkManager"
    )

    mod = networkmanager.scan(context)

    assert isinstance(mod, NetworkManager)
    assert mod.enable is True
    assert mod.dns == "none"
    assert mod.dhcp is None
    assert mod.wifi is not None
    assert mod.wifi.powersave is False
    assert mod.wifi.scanRandMacAddress is False
    assert mod.wifi.backend == "iwd"
    assert mod.settings["main"]["plugins"] == "keyfile,ifcfg-rh"
    assert mod.settings["main"]["dhcp"] == "dhclient"
    assert mod.resolve_claims() == {"networkmanager"}

    cfg = mod.to_config()
    assert cfg.get(("networking", "networkmanager", "enable")).value is True
    assert cfg.get(("networking", "networkmanager", "dns")).value == "none"
    assert cfg.get(("networking", "networkmanager", "wifi", "powersave")).value is False
    assert (
        cfg.get(("networking", "networkmanager", "wifi", "scanRandMacAddress")).value
        is False
    )
    assert cfg.get(("networking", "networkmanager", "wifi", "backend")).value == "iwd"


def test_networkmanager_scanner_unknown_enums(tmp_path, monkeypatch):
    nm_dir = tmp_path / "etc/NetworkManager"
    nm_dir.mkdir(parents=True)
    (nm_dir / "NetworkManager.conf").write_text(
        "[main]\ndhcp=dhclient\n[connection]\nwifi.powersave=0\n"
    )

    context = SystemContext(tmp_path)
    monkeypatch.setattr(
        context.systemctl, "is_enabled", lambda x: x == "NetworkManager"
    )

    mod = networkmanager.scan(context)
    assert isinstance(mod, NetworkManager)
    assert mod.dhcp is None
    assert mod.wifi is None
    assert mod.settings["main"]["dhcp"] == "dhclient"
    assert mod.settings["connection"]["wifi.powersave"] == 0


def _enable_networkmanager_unit(root):
    unit_dir = root / "usr/lib/systemd/system"
    wants_dir = root / "etc/systemd/system/multi-user.target.wants"
    unit_dir.mkdir(parents=True, exist_ok=True)
    wants_dir.mkdir(parents=True, exist_ok=True)
    unit_file = unit_dir / "NetworkManager.service"
    unit_file.write_text("[Unit]\nDescription=Network Manager\n")
    (wants_dir / "NetworkManager.service").symlink_to(
        "/usr/lib/systemd/system/NetworkManager.service"
    )


def test_networkmanager_omits_defaults_and_managed_keys(tmp_path):
    _enable_networkmanager_unit(tmp_path)
    nm_dir = tmp_path / "etc/NetworkManager"
    nm_dir.mkdir(parents=True)
    (nm_dir / "NetworkManager.conf").write_text(
        "[main]\n"
        "dns=default\n"
        "dhcp=internal\n"
        "plugins=keyfile\n"
        "rc-manager=unmanaged\n"
        "\n"
        "[keyfile]\n"
        "path=/etc/NetworkManager/system-connections\n"
        "unmanaged-devices=null\n"
        "\n"
        "[device]\n"
        "wifi.backend=wpa_supplicant\n"
        "wifi.scan-rand-mac-address=yes\n"
    )

    mod = networkmanager.scan(SystemContext(tmp_path))
    assert isinstance(mod, NetworkManager)
    assert mod.enable is True
    assert mod.dns == "default"
    assert mod.dhcp == "internal"
    assert mod.wifi is not None
    assert mod.wifi.scanRandMacAddress is True
    assert mod.wifi.backend == "wpa_supplicant"
    assert not mod.settings

    cfg = mod.to_config()
    filtered, _ = filter_defaults(cfg, mode=DefaultsMode.KEEP_ENABLE)
    assert filtered.get(("networking", "networkmanager", "enable")).value is True
    assert filtered.get(("networking", "networkmanager", "dns")) is None
    assert filtered.get(("networking", "networkmanager", "dhcp")) is None
    assert (
        filtered.get(("networking", "networkmanager", "wifi", "scanRandMacAddress"))
        is None
    )
    assert filtered.get(("networking", "networkmanager", "wifi", "backend")) is None
    assert ("networking", "networkmanager", "dns") not in filtered
    assert ("networking", "networkmanager", "dhcp") not in filtered
    assert ("networking", "networkmanager", "wifi") not in filtered
    assert ("networking", "networkmanager", "settings") not in filtered


def test_networkmanager_skips_empty_unmanaged_and_preserves_custom_keyfile(tmp_path):
    _enable_networkmanager_unit(tmp_path)
    nm_dir = tmp_path / "etc/NetworkManager"
    nm_dir.mkdir(parents=True)
    (nm_dir / "NetworkManager.conf").write_text(
        "[keyfile]\n"
        "path=/var/lib/NetworkManager/system-connections\n"
        "unmanaged-devices=\n"
    )

    mod = networkmanager.scan(SystemContext(tmp_path))
    assert isinstance(mod, NetworkManager)
    assert mod.settings == {
        "keyfile": {"path": "/var/lib/NetworkManager/system-connections"}
    }

    (nm_dir / "NetworkManager.conf").write_text(
        "[keyfile]\n"
        "path=/etc/NetworkManager/system-connections\n"
        "unmanaged-devices=interface-name:eth0\n"
    )
    mod2 = networkmanager.scan(SystemContext(tmp_path))
    assert isinstance(mod2, NetworkManager)
    assert mod2.settings == {"keyfile": {"unmanaged-devices": "interface-name:eth0"}}
