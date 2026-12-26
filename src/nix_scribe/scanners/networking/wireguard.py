"""Scanner for WireGuard interfaces (networking.wireguard).

Reads enabled ``wg-quick@<iface>.service`` units referencing
``/etc/wireguard/<iface>.conf`` and shadowed systemd-networkd ``.netdev`` files
with ``Kind=wireguard`` (plus matching ``.network`` addresses).

Raw ``PrivateKey`` and ``PresharedKey`` values are never emitted inline; they
are replaced with key/PSK file path placeholders to keep secrets out of the
world-readable Nix store while satisfying ``wireguard.nix`` assertions.
"""

import logging
import posixpath

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.parser import collect_shadowed_files
from nix_scribe.lib.parsers.scalars import parse_int
from nix_scribe.lib.parsers.systemd import parse_systemd_unit
from nix_scribe.lib.parsers.wireguard import (
    parse_wireguard,
    parse_wireguard_netdev,
    split_wireguard_list,
)
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.networking.wireguard import (
    WireGuard,
    WireGuardInterface,
    WireGuardPeer,
)

logger = logging.getLogger(__name__)

wireguard = Scanner("networking.wireguard")

WG_QUICK_TEMPLATE = "wg-quick@.service"
WG_QUICK_PREFIX = "wg-quick@"
WG_QUICK_SUFFIX = ".service"
WIREGUARD_CONFIG_DIR = "/etc/wireguard"
NETWORKD_DIRS = [
    "/etc/systemd/network",
    "/run/systemd/network",
    "/usr/lib/systemd/network",
    "/lib/systemd/network",
]


def _last(section: dict[str, list[str]], key: str) -> str | None:
    values = section.get(key)
    return values[-1] if values else None


def _build_peers(
    iface: str,
    raw_peers: list[dict[str, list[str]]],
    *,
    psk_key_file: bool = False,
) -> list[WireGuardPeer]:
    peers: list[WireGuardPeer] = []
    for idx, entry in enumerate(raw_peers):
        public_key = _last(entry, "publickey")
        if not public_key:
            continue

        peer = WireGuardPeer(publicKey=public_key)

        if psk_key_file and (psk_file := _last(entry, "presharedkeyfile")):
            peer.presharedKeyFile = psk_file
        elif _last(entry, "presharedkey"):
            peer.presharedKeyFile = posixpath.join(
                WIREGUARD_CONFIG_DIR, f"{iface}-peer-{idx}.psk"
            )

        if allowed := split_wireguard_list(entry.get("allowedips", [])):
            peer.allowedIPs = allowed

        if endpoint := _last(entry, "endpoint"):
            peer.endpoint = endpoint

        raw_keepalive = _last(entry, "persistentkeepalive")
        if raw_keepalive and raw_keepalive.lower() != "off":
            keepalive = parse_int(raw_keepalive, minimum=0, maximum=65535)
            if keepalive is not None:
                peer.persistentKeepalive = keepalive

        peers.append(peer)
    return peers


def _apply_table(mod: WireGuardInterface, raw_table: str | None) -> None:
    if not raw_table:
        return
    lower = raw_table.lower()
    if lower == "off":
        mod.allowedIPsAsRoutes = False
    elif lower != "auto":
        # wg-quick's "auto" selects the default table and is not a kernel table name.
        mod.table = raw_table


def _scan_wg_quick(context: SystemContext) -> dict[str, WireGuardInterface]:
    interfaces: dict[str, WireGuardInterface] = {}
    for unit in context.systemctl.enabled_instances(WG_QUICK_TEMPLATE):
        iface = unit.removeprefix(WG_QUICK_PREFIX).removesuffix(WG_QUICK_SUFFIX)
        if not iface:
            continue

        conf_path = posixpath.join(WIREGUARD_CONFIG_DIR, f"{iface}.conf")
        content = context.read_file(conf_path)
        if content is None:
            logger.debug("Skipping %s: %s not readable", unit, conf_path)
            continue

        parsed = parse_wireguard(content)
        cfg = parsed.interface

        # wireguard.nix fails eval if both privateKey and privateKeyFile are null.
        mod = WireGuardInterface(
            privateKeyFile=posixpath.join(WIREGUARD_CONFIG_DIR, f"{iface}.key")
        )

        if ips := split_wireguard_list(cfg.get("address", [])):
            mod.ips = ips

        if (
            port := parse_int(_last(cfg, "listenport"), minimum=1, maximum=65535)
        ) is not None:
            mod.listenPort = port

        if (mtu := parse_int(_last(cfg, "mtu"), minimum=1)) is not None:
            mod.mtu = mtu

        raw_fwmark = _last(cfg, "fwmark")
        if raw_fwmark and raw_fwmark.lower() != "off":
            mod.fwMark = raw_fwmark

        _apply_table(mod, _last(cfg, "table"))

        if peers := _build_peers(iface, parsed.peers):
            mod.peers = peers

        interfaces[iface] = mod
    return interfaces


def _collect_networkd_ips(context: SystemContext) -> dict[str, list[str]]:
    addresses: dict[str, list[str]] = {}
    for path in collect_shadowed_files(context, NETWORKD_DIRS, suffix=".network"):
        content = context.read_file(path)
        if content is None:
            continue
        unit = parse_systemd_unit(content)
        iface = unit.get("Match", "Name")
        if not iface:
            continue
        ips = unit.get_all("Network", "Address") + unit.get_all("Address", "Address")
        if ips:
            addresses.setdefault(iface, []).extend(ips)
    return addresses


def _scan_networkd(
    context: SystemContext,
    existing: set[str],
) -> dict[str, WireGuardInterface]:
    interfaces: dict[str, WireGuardInterface] = {}
    network_ips = _collect_networkd_ips(context)

    for path in collect_shadowed_files(context, NETWORKD_DIRS, suffix=".netdev"):
        content = context.read_file(path)
        if content is None:
            continue
        parsed = parse_wireguard_netdev(content)
        if parsed is None:
            continue
        iface = _last(parsed.netdev, "name")
        if not iface or iface in existing or iface in interfaces:
            continue

        wg = parsed.wireguard
        key_file = _last(wg, "privatekeyfile") or posixpath.join(
            WIREGUARD_CONFIG_DIR, f"{iface}.key"
        )
        mod = WireGuardInterface(privateKeyFile=key_file)

        if ips := network_ips.get(iface):
            mod.ips = ips

        if (mtu := parse_int(_last(parsed.netdev, "mtubytes"), minimum=1)) is not None:
            mod.mtu = mtu

        if (
            port := parse_int(_last(wg, "listenport"), minimum=1, maximum=65535)
        ) is not None:
            mod.listenPort = port

        if fwmark := _last(wg, "firewallmark"):
            mod.fwMark = fwmark

        _apply_table(mod, _last(wg, "routetable"))

        if (metric := parse_int(_last(wg, "routemetric"), minimum=0)) is not None:
            mod.metric = metric

        if peers := _build_peers(iface, parsed.peers, psk_key_file=True):
            mod.peers = peers

        interfaces[iface] = mod
    return interfaces


@wireguard.scanner()
def scan(context: SystemContext) -> WireGuard | None:
    interfaces = _scan_wg_quick(context)
    interfaces.update(_scan_networkd(context, set(interfaces)))

    if not interfaces:
        return None

    return WireGuard(enable=True, interfaces=interfaces)
