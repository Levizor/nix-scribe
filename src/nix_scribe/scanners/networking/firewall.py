import logging
import os
from dataclasses import dataclass, field
from typing import Any

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.firewalld import (
    parse_firewalld_service,
    parse_firewalld_zone,
)
from nix_scribe.lib.parsers.kv import is_truthy, parse_kv
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.parsers.ufw import parse_ufw_rules
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.networking.firewall import Firewall, FirewallInterface

logger = logging.getLogger(__name__)

firewall = Scanner("networking.firewall", phase=ScannerPhase.NORMAL)

FIREWALLD_UNIT = "firewalld.service"
FIREWALLD_CONF_PATH = "/etc/firewalld/firewalld.conf"
FIREWALLD_ETC_ZONES_DIR = "/etc/firewalld/zones"
FIREWALLD_ZONE_DIRS = [
    "/etc/firewalld/zones",
    "/usr/lib/firewalld/zones",
    "/lib/firewalld/zones",
]
FIREWALLD_SERVICE_DIRS = [
    "/etc/firewalld/services",
    "/usr/lib/firewalld/services",
    "/lib/firewalld/services",
]
FIREWALLD_DEFAULT_ZONE = "public"
FIREWALLD_BUILTIN_NIXOS_SERVICES = frozenset({"dhcpv6-client"})

UFW_UNIT = "ufw.service"
UFW_CONF_PATH = "/etc/ufw/ufw.conf"
UFW_DEFAULT_PATH = "/etc/default/ufw"
UFW_USER_RULE_CANDIDATES = (
    ("/etc/ufw/user.rules", "/lib/ufw/user.rules"),
    ("/etc/ufw/user6.rules", "/lib/ufw/user6.rules"),
)
UFW_BEFORE_RULES_PATH = "/etc/ufw/before.rules"
UFW_INPUT_CHAINS = frozenset({"ufw-user-input", "ufw6-user-input"})
UFW_ALLOW_TARGETS = frozenset({"ACCEPT", "ufw-user-limit-accept"})
UFW_BENIGN_MODULES = frozenset({"tcp", "udp", "multiport", "comment"})
UFW_ANY_ADDRESSES = frozenset({"0.0.0.0/0", "::/0"})
UFW_PING_TYPES = frozenset({"echo-request", "8"})

RAW_FIREWALL_UNITS = (
    "nftables.service",
    "iptables.service",
    "ip6tables.service",
    "netfilter-persistent.service",
)

MIN_PORT = 0
MAX_PORT = 65535


@dataclass
class _PortAccumulator:
    tcp_ports: set[int] = field(default_factory=set)
    tcp_ranges: set[tuple[int, int]] = field(default_factory=set)
    udp_ports: set[int] = field(default_factory=set)
    udp_ranges: set[tuple[int, int]] = field(default_factory=set)

    def add_port_spec(self, protocol: str, spec: str, sep: str) -> None:
        proto = protocol.lower()
        if proto not in ("tcp", "udp"):
            return

        ports = self.tcp_ports if proto == "tcp" else self.udp_ports
        ranges = self.tcp_ranges if proto == "tcp" else self.udp_ranges

        if sep in spec:
            parts = spec.split(sep, 1)
            try:
                start = int(parts[0].strip())
                end = int(parts[1].strip())
            except ValueError:
                return
            if MIN_PORT <= start <= end <= MAX_PORT:
                if start == end:
                    ports.add(start)
                else:
                    ranges.add((start, end))
            return

        try:
            port = int(spec.strip())
        except ValueError:
            return
        if MIN_PORT <= port <= MAX_PORT:
            ports.add(port)

    def merge(self, other: "_PortAccumulator") -> None:
        self.tcp_ports.update(other.tcp_ports)
        self.tcp_ranges.update(other.tcp_ranges)
        self.udp_ports.update(other.udp_ports)
        self.udp_ranges.update(other.udp_ranges)

    def is_empty(self) -> bool:
        return not (
            self.tcp_ports or self.tcp_ranges or self.udp_ports or self.udp_ranges
        )

    def apply_to(self, target: Firewall | FirewallInterface) -> None:
        if self.tcp_ports:
            target.allowedTCPPorts = sorted(self.tcp_ports)
        if self.tcp_ranges:
            target.allowedTCPPortRanges = [
                {"from": start, "to": end} for start, end in sorted(self.tcp_ranges)
            ]
        if self.udp_ports:
            target.allowedUDPPorts = sorted(self.udp_ports)
        if self.udp_ranges:
            target.allowedUDPPortRanges = [
                {"from": start, "to": end} for start, end in sorted(self.udp_ranges)
            ]


def _find_first_file(
    context: SystemContext, directories: list[str], filename: str
) -> str | None:
    for directory in directories:
        candidate = os.path.join(directory, filename)
        if not context.is_masked(candidate) and context.is_file(candidate):
            return candidate
    return None


def _resolve_firewalld_service(
    context: SystemContext,
    service_reader: ConfigReader,
    service_name: str,
    cache: dict[str, list[dict[str, str]]],
    visiting: set[str] | None = None,
) -> list[dict[str, str]]:
    if service_name in FIREWALLD_BUILTIN_NIXOS_SERVICES:
        return []
    if service_name in cache:
        return cache[service_name]

    active = visiting if visiting is not None else set()
    if service_name in active:
        return []
    active.add(service_name)

    service_path = _find_first_file(
        context, FIREWALLD_SERVICE_DIRS, f"{service_name}.xml"
    )
    if service_path is None:
        logger.debug("firewalld service XML not found for %s", service_name)
        active.discard(service_name)
        cache[service_name] = []
        return []

    parsed = service_reader.read_config(service_path)
    ports: list[dict[str, str]] = list(parsed.get("ports", []))
    for included in parsed.get("includes", []):
        ports.extend(
            _resolve_firewalld_service(
                context, service_reader, included, cache, visiting=active
            )
        )

    active.discard(service_name)
    cache[service_name] = ports
    return ports


def _collect_firewalld_zone_ports(
    context: SystemContext,
    zone: dict[str, Any],
    service_reader: ConfigReader,
    service_cache: dict[str, list[dict[str, str]]],
) -> _PortAccumulator:
    acc = _PortAccumulator()
    for port_entry in zone.get("ports", []):
        acc.add_port_spec(port_entry["protocol"], port_entry["port"], sep="-")

    for service_name in zone.get("services", []):
        for port_entry in _resolve_firewalld_service(
            context, service_reader, service_name, service_cache
        ):
            acc.add_port_spec(port_entry["protocol"], port_entry["port"], sep="-")

    return acc


def _apply_ports_and_interfaces(
    mod: Firewall,
    global_ports: _PortAccumulator,
    trusted_interfaces: set[str],
    per_iface_ports: dict[str, _PortAccumulator],
) -> None:
    global_ports.apply_to(mod)

    clean_trusted = sorted(iface for iface in trusted_interfaces if iface != "lo")
    if clean_trusted:
        mod.trustedInterfaces = clean_trusted

    trusted_set = set(clean_trusted)
    interfaces: dict[str, FirewallInterface] = {}
    for iface in sorted(per_iface_ports):
        if iface == "lo" or iface in trusted_set:
            continue
        acc = per_iface_ports[iface]
        if acc.is_empty():
            continue
        iface_mod = FirewallInterface()
        acc.apply_to(iface_mod)
        interfaces[iface] = iface_mod

    if interfaces:
        mod.interfaces = interfaces


def _scan_firewalld(context: SystemContext) -> Firewall:
    kv_reader = ConfigReader(context, parse_kv, normalize=False)
    conf = (
        kv_reader.read_config(FIREWALLD_CONF_PATH)
        if not context.is_masked(FIREWALLD_CONF_PATH)
        and context.is_file(FIREWALLD_CONF_PATH)
        else {}
    )
    default_zone_name = (
        str(conf.get("DefaultZone", "")).strip() or FIREWALLD_DEFAULT_ZONE
    )

    zone_reader = ConfigReader(context, parse_firewalld_zone, normalize=False)
    service_reader = ConfigReader(context, parse_firewalld_service, normalize=False)
    service_cache: dict[str, list[dict[str, str]]] = {}

    default_zone_path = _find_first_file(
        context, FIREWALLD_ZONE_DIRS, f"{default_zone_name}.xml"
    )
    default_zone = (
        zone_reader.read_config(default_zone_path)
        if default_zone_path is not None
        else {}
    )

    if default_zone.get("target") == "ACCEPT":
        return Firewall(enable=False)

    mod = Firewall(enable=True)
    mod.claim("iptables", "firewalld")

    global_ports = _PortAccumulator()
    trusted_interfaces: set[str] = set()
    per_iface_ports: dict[str, _PortAccumulator] = {}

    if default_zone:
        global_ports.merge(
            _collect_firewalld_zone_ports(
                context, default_zone, service_reader, service_cache
            )
        )

        target = default_zone.get("target")
        icmp_blocks = set(default_zone.get("icmp_blocks", []))
        icmp_inversion = bool(default_zone.get("icmp_block_inversion", False))

        if target == "%%REJECT%%":
            mod.rejectPackets = True
            mod.allowPing = False
        elif target == "DROP":
            mod.allowPing = False
        elif (not icmp_inversion and "echo-request" in icmp_blocks) or (
            icmp_inversion and "echo-request" not in icmp_blocks
        ):
            mod.allowPing = False

    log_denied = str(conf.get("LogDenied", "")).strip().lower()
    if log_denied == "unicast":
        mod.logRefusedPackets = True
    elif log_denied == "all":
        mod.logRefusedPackets = True
        mod.logRefusedUnicastsOnly = False

    if context.is_dir(FIREWALLD_ETC_ZONES_DIR):
        for filename in context.list_directory(FIREWALLD_ETC_ZONES_DIR):
            if not filename.endswith(".xml"):
                continue
            zone_name = filename.removesuffix(".xml")
            if not zone_name or zone_name == default_zone_name:
                continue

            zone_path = os.path.join(FIREWALLD_ETC_ZONES_DIR, filename)
            if context.is_masked(zone_path) or not context.is_file(zone_path):
                continue

            zone = zone_reader.read_config(zone_path)
            if not zone:
                continue

            zone_ifaces = [
                iface for iface in zone.get("interfaces", []) if iface != "lo"
            ]
            if not zone_ifaces:
                continue

            if zone.get("target") == "ACCEPT":
                trusted_interfaces.update(zone_ifaces)
            else:
                zone_ports = _collect_firewalld_zone_ports(
                    context, zone, service_reader, service_cache
                )
                for iface in zone_ifaces:
                    per_iface_ports.setdefault(iface, _PortAccumulator()).merge(
                        zone_ports
                    )

    _apply_ports_and_interfaces(mod, global_ports, trusted_interfaces, per_iface_ports)
    return mod


def _is_unrestricted_ufw_allow(rule: dict[str, Any]) -> bool:
    if rule["table"] != "filter" or rule["chain"] not in UFW_INPUT_CHAINS:
        return False
    if rule["target"] not in UFW_ALLOW_TARGETS:
        return False
    if rule["negated"] or rule["out_interface"] is not None:
        return False
    if rule["source"] is not None and rule["source"] not in UFW_ANY_ADDRESSES:
        return False
    if rule["destination"] is not None and rule["destination"] not in UFW_ANY_ADDRESSES:
        return False
    if rule["sports"]:
        return False
    if not set(rule["modules"]).issubset(UFW_BENIGN_MODULES):
        return False
    return True


def _ufw_before_rules_blocks_ping(
    context: SystemContext, rules_reader: ConfigReader
) -> bool:
    if context.is_masked(UFW_BEFORE_RULES_PATH) or not context.is_file(
        UFW_BEFORE_RULES_PATH
    ):
        return False

    parsed = rules_reader.read_config(UFW_BEFORE_RULES_PATH)
    before_input_rules = [
        rule
        for rule in parsed.get("rules", [])
        if rule["table"] == "filter" and rule["chain"] == "ufw-before-input"
    ]
    if not before_input_rules:
        return False

    for rule in before_input_rules:
        if (
            rule["protocol"] == "icmp"
            and rule["icmp_type"] in UFW_PING_TYPES
            and not rule["negated"]
            and rule["in_interface"] is None
            and (rule["source"] is None or rule["source"] in UFW_ANY_ADDRESSES)
            and (
                rule["destination"] is None or rule["destination"] in UFW_ANY_ADDRESSES
            )
        ):
            if rule["target"] in ("DROP", "REJECT"):
                return True
            if rule["target"] == "ACCEPT":
                return False

    return True


def _scan_ufw(context: SystemContext, ufw_conf: dict[str, Any]) -> Firewall:
    kv_reader = ConfigReader(context, parse_kv, normalize=False)
    default_conf = (
        kv_reader.read_config(UFW_DEFAULT_PATH)
        if not context.is_masked(UFW_DEFAULT_PATH) and context.is_file(UFW_DEFAULT_PATH)
        else {}
    )
    default_input_policy = (
        str(default_conf.get("DEFAULT_INPUT_POLICY", "")).strip().upper()
    )
    if default_input_policy == "ACCEPT":
        return Firewall(enable=False)

    mod = Firewall(enable=True)
    mod.claim("iptables")

    if default_input_policy == "REJECT":
        mod.rejectPackets = True

    loglevel = str(ufw_conf.get("LOGLEVEL", "")).strip().lower()
    if loglevel in ("high", "full"):
        mod.logRefusedPackets = True

    rules_reader = ConfigReader(context, parse_ufw_rules, normalize=False)
    global_ports = _PortAccumulator()
    trusted_interfaces: set[str] = set()
    per_iface_ports: dict[str, _PortAccumulator] = {}

    for candidates in UFW_USER_RULE_CANDIDATES:
        rule_path = next(
            (
                path
                for path in candidates
                if not context.is_masked(path) and context.is_file(path)
            ),
            None,
        )
        if rule_path is None:
            continue

        parsed = rules_reader.read_config(rule_path)
        for rule in parsed.get("rules", []):
            if not _is_unrestricted_ufw_allow(rule):
                continue

            iface = rule["in_interface"]
            proto = rule["protocol"]
            dports = rule["dports"]

            if iface is not None and proto in (None, "all") and not dports:
                if iface != "lo":
                    trusted_interfaces.add(iface)
            elif proto in ("tcp", "udp") and dports:
                if iface is None:
                    for port_spec in dports:
                        global_ports.add_port_spec(proto, port_spec, sep=":")
                elif iface != "lo":
                    acc = per_iface_ports.setdefault(iface, _PortAccumulator())
                    for port_spec in dports:
                        acc.add_port_spec(proto, port_spec, sep=":")

    if _ufw_before_rules_blocks_ping(context, rules_reader):
        mod.allowPing = False

    _apply_ports_and_interfaces(mod, global_ports, trusted_interfaces, per_iface_ports)
    return mod


@firewall.scanner()
def scan(context: SystemContext) -> Firewall | None:
    if context.systemctl.is_enabled(FIREWALLD_UNIT):
        return _scan_firewalld(context)

    kv_reader = ConfigReader(context, parse_kv, normalize=False)
    ufw_conf = (
        kv_reader.read_config(UFW_CONF_PATH)
        if not context.is_masked(UFW_CONF_PATH) and context.is_file(UFW_CONF_PATH)
        else {}
    )
    ufw_unit_enabled = context.systemctl.is_enabled(UFW_UNIT)
    ufw_conf_enabled = is_truthy(ufw_conf.get("ENABLED"))

    if ufw_unit_enabled and ufw_conf_enabled:
        return _scan_ufw(context, ufw_conf)

    if any(context.systemctl.is_enabled(unit) for unit in RAW_FIREWALL_UNITS):
        return None

    firewalld_disabled = context.systemctl.is_disabled(
        FIREWALLD_UNIT
    ) or context.systemctl.is_masked(FIREWALLD_UNIT)
    ufw_disabled = (
        ("ENABLED" in ufw_conf and not ufw_conf_enabled)
        or context.systemctl.is_disabled(UFW_UNIT)
        or context.systemctl.is_masked(UFW_UNIT)
    )

    if firewalld_disabled or ufw_disabled:
        return Firewall(enable=False)

    return None
