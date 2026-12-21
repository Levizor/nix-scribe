"""Scan firewalld and UFW configuration into NixOS networking.firewall.

Runs in ScannerPhase.LATE so global ports opened by default by other NixOS
modules (claimed via PortClaim) can be omitted. NixOS defaults
networking.firewall.enable to true, so enable = false is emitted only when
firewalld or UFW is explicitly disabled or default-accept. Active raw
nftables/iptables units return None rather than misrepresenting custom rulesets.
"""

import posixpath
from typing import Any

from nix_scribe.lib.claims import ClaimRegistry
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.firewalld import (
    parse_firewalld_service,
    parse_firewalld_zone,
)
from nix_scribe.lib.parsers.kv import is_truthy, parse_kv
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.parsers.ufw import parse_ufw_rules
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.networking.firewall import (
    Firewall,
    FirewallInterface,
    PortClaim,
)

firewall = Scanner("networking.firewall", phase=ScannerPhase.LATE)

FIREWALLD_UNIT = "firewalld.service"
FIREWALLD_CONF_PATH = "/etc/firewalld/firewalld.conf"
FIREWALLD_ETC_ZONES_DIR = "/etc/firewalld/zones"
FIREWALLD_DIRS = ("/etc/firewalld", "/usr/lib/firewalld", "/lib/firewalld")

UFW_UNIT = "ufw.service"
UFW_CONF_PATH = "/etc/ufw/ufw.conf"
UFW_DEFAULT_PATH = "/etc/default/ufw"
UFW_BEFORE_RULES_PATH = "/etc/ufw/before.rules"
UFW_USER_RULE_CANDIDATES = (
    ["/etc/ufw/user.rules", "/lib/ufw/user.rules"],
    ["/etc/ufw/user6.rules", "/lib/ufw/user6.rules"],
)
UFW_ANY_ADDRESSES = frozenset({None, "0.0.0.0/0", "::/0"})

RAW_FIREWALL_UNITS = (
    "nftables.service",
    "iptables.service",
    "ip6tables.service",
    "netfilter-persistent.service",
)


def _read_first(reader: ConfigReader, paths: list[str]) -> dict[str, Any]:
    return reader.read_shadowed_configs([], base_files=paths)


class _RuleSet:
    def __init__(self) -> None:
        self.ports: dict[str | None, dict[str, set[tuple[int, int]]]] = {}
        self.trusted: set[str] = set()

    def add(self, proto: str, start: int, end: int, iface: str | None = None) -> None:
        if proto in ("tcp", "udp") and iface != "lo":
            self.ports.setdefault(iface, {}).setdefault(proto, set()).add((start, end))

    def trust(self, iface: str) -> None:
        # NixOS trusts loopback unconditionally, so omit lo from trustedInterfaces.
        if iface != "lo":
            self.trusted.add(iface)

    def apply_to(
        self,
        mod: Firewall,
        claimed_ports: set[tuple[str, int, int]] | None = None,
    ) -> None:
        for iface, by_proto in sorted(
            self.ports.items(), key=lambda kv: (kv[0] is not None, kv[0] or "")
        ):
            if iface in self.trusted:
                continue
            target: Any = mod
            if iface is not None:
                target = mod.interfaces.setdefault(iface, FirewallInterface())
            for proto, specs in by_proto.items():
                if iface is None and claimed_ports:
                    specs = {
                        (s, e) for s, e in specs if (proto, s, e) not in claimed_ports
                    }
                tag = proto.upper()
                if singles := sorted(s for s, e in specs if s == e):
                    setattr(target, f"allowed{tag}Ports", singles)
                if ranges := [{"from": s, "to": e} for s, e in sorted(specs) if s != e]:
                    setattr(target, f"allowed{tag}PortRanges", ranges)
        if self.trusted:
            mod.trustedInterfaces = sorted(self.trusted)


def _scan_firewalld(
    context: SystemContext,
    kv_reader: ConfigReader,
    claimed_ports: set[tuple[str, int, int]] | None = None,
) -> Firewall:
    conf = _read_first(kv_reader, [FIREWALLD_CONF_PATH])
    default_zone_name = str(conf.get("DefaultZone", "")).strip() or "public"
    zone_reader = ConfigReader(context, parse_firewalld_zone, normalize=False)
    default_zone = _read_first(
        zone_reader, [f"{d}/zones/{default_zone_name}.xml" for d in FIREWALLD_DIRS]
    )
    # Default zone target ACCEPT (e.g. trusted) allows all inbound traffic, matching
    # an unfirewalled host in NixOS.
    if default_zone.get("target") == "ACCEPT":
        return Firewall(enable=False)

    service_reader = ConfigReader(context, parse_firewalld_service, normalize=False)
    service_cache: dict[str, list[dict[str, Any]]] = {}

    def _resolve_service(name: str, visiting: set[str]) -> list[dict[str, Any]]:
        # NixOS opens UDP 546 for DHCPv6 automatically, so skip firewalld's entry.
        if name == "dhcpv6-client" or name in visiting:
            return []
        if name not in service_cache:
            visiting.add(name)
            parsed = _read_first(
                service_reader, [f"{d}/services/{name}.xml" for d in FIREWALLD_DIRS]
            )
            ports = list(parsed.get("ports", []))
            for inc in parsed.get("includes", []):
                ports.extend(_resolve_service(inc, visiting))
            visiting.discard(name)
            service_cache[name] = ports
        return service_cache[name]

    def _add_zone_ports(zone: dict[str, Any], iface: str | None = None) -> None:
        entries = list(zone.get("ports", []))
        for svc in zone.get("services", []):
            entries.extend(_resolve_service(svc, set()))
        for entry in entries:
            rules.add(entry["protocol"], entry["start"], entry["end"], iface)

    mod = Firewall(enable=True)
    mod.claim("iptables", "firewalld")
    rules = _RuleSet()
    _add_zone_ports(default_zone)

    target = default_zone.get("target")
    if target == "%%REJECT%%":
        mod.rejectPackets = True
    if target in ("%%REJECT%%", "DROP") or (
        ("echo-request" in default_zone.get("icmp_blocks", ()))
        != bool(default_zone.get("icmp_block_inversion"))
    ):
        mod.allowPing = False

    log_denied = str(conf.get("LogDenied", "")).strip().lower()
    if log_denied in ("unicast", "all"):
        mod.logRefusedPackets = True
    if log_denied == "all":
        mod.logRefusedUnicastsOnly = False

    for zone_path in context.list_files(FIREWALLD_ETC_ZONES_DIR, suffix=".xml"):
        if posixpath.basename(zone_path) in (".xml", f"{default_zone_name}.xml"):
            continue
        zone = zone_reader.read_config(zone_path)
        for iface in zone.get("interfaces", []):
            if zone.get("target") == "ACCEPT":
                rules.trust(iface)
            else:
                _add_zone_ports(zone, iface)
    rules.apply_to(mod, claimed_ports)
    return mod


def _ufw_unrestricted(r: dict[str, Any]) -> bool:
    # Only match any-source/destination rules so scoped UFW rules aren't widened
    # into global NixOS allowed*Ports entries.
    return (
        r["table"] == "filter"
        and not r["negated"]
        and r["source"] in UFW_ANY_ADDRESSES
        and r["destination"] in UFW_ANY_ADDRESSES
    )


def _ufw_blocks_ping(rules_reader: ConfigReader) -> bool:
    # UFW permits ICMP echo-request in before.rules by default; dropping or removing
    # that rule maps to allowPing = false.
    found_before = False
    for r in _read_first(rules_reader, [UFW_BEFORE_RULES_PATH]).get("rules", []):
        if r["table"] != "filter" or r["chain"] != "ufw-before-input":
            continue
        found_before = True
        if (
            _ufw_unrestricted(r)
            and r["protocol"] == "icmp"
            and r["icmp_type"] in ("echo-request", "8")
            and r["in_interface"] is None
            and r["target"] in ("DROP", "REJECT", "ACCEPT")
        ):
            return r["target"] != "ACCEPT"
    return found_before


def _scan_ufw(
    context: SystemContext,
    kv_reader: ConfigReader,
    ufw_conf: dict[str, Any],
    claimed_ports: set[tuple[str, int, int]] | None = None,
) -> Firewall:
    default_conf = _read_first(kv_reader, [UFW_DEFAULT_PATH])
    policy = str(default_conf.get("DEFAULT_INPUT_POLICY", "")).strip().upper()
    if policy == "ACCEPT":
        return Firewall(enable=False)

    mod = Firewall(enable=True)
    mod.claim("iptables")
    if policy == "REJECT":
        mod.rejectPackets = True
    if str(ufw_conf.get("LOGLEVEL", "")).strip().lower() in ("high", "full"):
        mod.logRefusedPackets = True

    rules_reader = ConfigReader(context, parse_ufw_rules, normalize=False)
    rules = _RuleSet()
    for candidates in UFW_USER_RULE_CANDIDATES:
        for r in _read_first(rules_reader, candidates).get("rules", []):
            if not (
                _ufw_unrestricted(r)
                and r["chain"] in ("ufw-user-input", "ufw6-user-input")
                and r["target"] in ("ACCEPT", "ufw-user-limit-accept")
                and r["out_interface"] is None
                and not r["sports"]
                and set(r["modules"]) <= {"tcp", "udp", "multiport", "comment"}
            ):
                continue
            iface, proto, dports = r["in_interface"], r["protocol"], r["dports"]
            if iface and proto in (None, "all") and not dports:
                rules.trust(iface)
            elif proto in ("tcp", "udp"):
                for start, end in dports:
                    rules.add(proto, start, end, iface)

    if _ufw_blocks_ping(rules_reader):
        mod.allowPing = False
    rules.apply_to(mod, claimed_ports)
    return mod


@firewall.scanner()
def scan(
    context: SystemContext, claims: ClaimRegistry | None = None
) -> Firewall | None:
    claimed_ports = (
        {
            (c.proto, c.start, c.end)
            for c in claims.of_type(PortClaim)
            if c.end is not None
        }
        if claims is not None
        else set()
    )
    kv_reader = ConfigReader(context, parse_kv, normalize=False)
    if context.systemctl.is_enabled(FIREWALLD_UNIT):
        return _scan_firewalld(context, kv_reader, claimed_ports)

    ufw_conf = _read_first(kv_reader, [UFW_CONF_PATH])
    ufw_enabled = is_truthy(ufw_conf.get("ENABLED"))
    if context.systemctl.is_enabled(UFW_UNIT) and ufw_enabled:
        return _scan_ufw(context, kv_reader, ufw_conf, claimed_ports)

    if any(context.systemctl.is_enabled(unit) for unit in RAW_FIREWALL_UNITS):
        return None

    # Emit enable = false only when firewalld/UFW is explicitly disabled or masked,
    # avoiding false disables on minimal containers or raw nftables/iptables hosts.
    disabled = ("ENABLED" in ufw_conf and not ufw_enabled) or any(
        context.systemctl.is_disabled(u) or context.systemctl.is_masked(u)
        for u in (FIREWALLD_UNIT, UFW_UNIT)
    )
    return Firewall(enable=False) if disabled else None
