"""Scanner for NetworkManager (networking.networkmanager).

Reads /etc/NetworkManager/NetworkManager.conf and drop-ins under
/etc/NetworkManager/conf.d/. Maps dedicated NixOS options (dns, dhcp, wifi.*)
when they differ from NixOS defaults, strips NixOS-managed or default INI keys
(main.rc-manager, main.plugins=keyfile, keyfile.path, null unmanaged-devices),
and preserves remaining non-empty sections in settings.
"""

import logging
from typing import Any

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.ini import parse_bool, parse_ini
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.networking.networkmanager import (
    NetworkManager,
    NetworkManagerWifi,
)

logger = logging.getLogger(__name__)

NETWORKMANAGER_CONFIG_PATHS = [
    "/etc/NetworkManager/NetworkManager.conf",
    "/etc/NetworkManager/conf.d",
]

VALID_DNS_MODES = {"default", "dnsmasq", "systemd-resolved", "none"}
VALID_DHCP_BACKENDS = {"dhcpcd", "internal"}
VALID_WIFI_BACKENDS = {"wpa_supplicant", "iwd"}

DEFAULT_DNS_MODE = "default"
DEFAULT_DHCP_BACKEND = "internal"
DEFAULT_WIFI_BACKEND = "wpa_supplicant"
DEFAULT_SCAN_RAND_MAC_ADDRESS = True
DEFAULT_MAIN_PLUGINS = "keyfile"
DEFAULT_KEYFILE_PATH = "/etc/NetworkManager/system-connections"

networkmanager = Scanner("networking.networkmanager")


def _parse_powersave(val: Any) -> bool | None:
    s = str(val).lower()
    if s in ("3", "true", "yes"):
        return True
    if s in ("2", "false", "no"):
        return False
    return None


@networkmanager.scanner()
def scan(context: SystemContext) -> NetworkManager | None:
    if not context.systemctl.is_enabled("NetworkManager"):
        return None

    mod = NetworkManager(enable=True)

    reader = ConfigReader(context, parse_ini, normalize=True)
    raw_config = reader.read_merge_configs_from_paths_list(NETWORKMANAGER_CONFIG_PATHS)
    settings = {sec: dict(opts) for sec, opts in raw_config.items()}

    main = settings.get("main", {})
    if main.get("dns") in VALID_DNS_MODES:
        dns = main.pop("dns")
        if dns != DEFAULT_DNS_MODE:
            mod.dns = dns
    if main.get("dhcp") in VALID_DHCP_BACKENDS:
        dhcp = main.pop("dhcp")
        if dhcp != DEFAULT_DHCP_BACKEND:
            mod.dhcp = dhcp
    if main.get("plugins") == DEFAULT_MAIN_PLUGINS:
        main.pop("plugins")
    # NixOS manages rc-manager automatically based on dns/resolvconf/resolved.
    main.pop("rc-manager", None)

    keyfile = settings.get("keyfile", {})
    if keyfile.get("path") == DEFAULT_KEYFILE_PATH:
        keyfile.pop("path")
    if "unmanaged-devices" in keyfile:
        unmanaged = keyfile["unmanaged-devices"]
        # Guard against literal "null" or empty values emitted by generated configs.
        if unmanaged is None or str(unmanaged).strip().lower() in ("", "null"):
            keyfile.pop("unmanaged-devices")

    wifi = NetworkManagerWifi()
    conn = settings.get("connection", {})
    if (
        "wifi.powersave" in conn
        and (ps := _parse_powersave(conn["wifi.powersave"])) is not None
    ):
        wifi.powersave = ps
        conn.pop("wifi.powersave")

    device = settings.get("device", {})
    if (
        "wifi.scan-rand-mac-address" in device
        and (rand := parse_bool(device["wifi.scan-rand-mac-address"])) is not None
    ):
        device.pop("wifi.scan-rand-mac-address")
        if rand != DEFAULT_SCAN_RAND_MAC_ADDRESS:
            wifi.scanRandMacAddress = rand
    if device.get("wifi.backend") in VALID_WIFI_BACKENDS:
        backend = device.pop("wifi.backend")
        if backend != DEFAULT_WIFI_BACKEND:
            wifi.backend = backend

    if wifi.to_dict():
        mod.wifi = wifi

    if clean_settings := {s: opts for s, opts in settings.items() if opts}:
        mod.settings = clean_settings

    return mod
