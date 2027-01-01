"""Host firewall policy reader and openFirewall reconciliation helper.

Reads UFW, firewalld, and raw firewall systemd units lazily once per
``SystemContext`` so both ``networking.firewall`` and service scanners with
default-true ``openFirewall`` options share a single consistent view of the
source host's firewall policy.
"""

from __future__ import annotations

import logging
import posixpath
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Literal

from nix_scribe.lib.claims import PortClaim
from nix_scribe.lib.config_reader import ConfigReader
from nix_scribe.lib.parsers.firewalld import (
    parse_firewalld_service,
    parse_firewalld_zone,
)
from nix_scribe.lib.parsers.kv import is_truthy, parse_kv
from nix_scribe.lib.parsers.ufw import parse_ufw_rules

if TYPE_CHECKING:
    from nix_scribe.lib.context import SystemContext
    from nix_scribe.lib.diagnostics import Diagnostics
    from nix_scribe.lib.nix_module import NixModule

logger = logging.getLogger(__name__)

FIREWALLD_UNIT = "firewalld.service"
FIREWALLD_CONF_PATH = "/etc/firewalld/firewalld.conf"
FIREWALLD_ETC_ZONES_DIR = "/etc/firewalld/zones"
FIREWALLD_DIRS = ("/etc/firewalld", "/usr/lib/firewalld", "/lib/firewalld")

UFW_UNIT = "ufw.service"
UFW_CONF_PATH = "/etc/ufw/ufw.conf"
UFW_DEFAULT_PATH = "/etc/default/ufw"
UFW_BEFORE_RULES_PATH = "/etc/ufw/before.rules"
UFW_BEFORE6_RULES_PATH = "/etc/ufw/before6.rules"
UFW_USER_RULE_CANDIDATES = (
    ["/etc/ufw/user.rules", "/lib/ufw/user.rules"],
    ["/etc/ufw/user6.rules", "/lib/ufw/user6.rules"],
)
UFW_ANY_ADDRESSES = frozenset({None, "0.0.0.0/0", "::/0"})
UFW_MDNS_DESTINATIONS = frozenset(
    {"224.0.0.251", "224.0.0.251/32", "ff02::fb", "ff02::fb/128"}
)

RAW_FIREWALL_UNITS = (
    "nftables.service",
    "iptables.service",
    "ip6tables.service",
    "netfilter-persistent.service",
)


@dataclass(frozen=True, slots=True)
class FirewallWarning:
    """Non-translatable firewall rule or backend notice collected during policy parsing."""

    code: str
    message: str
    path: str | None = None
    hint: str | None = None


def merge_port_intervals(
    intervals: Iterable[tuple[int, int]],
) -> list[tuple[int, int]]:
    """Merges overlapping and adjacent inclusive ``(start, end)`` port ranges."""
    ordered = sorted(intervals)
    if not ordered:
        return []
    merged: list[tuple[int, int]] = [ordered[0]]
    for start, end in ordered[1:]:
        prev_start, prev_end = merged[-1]
        if start <= prev_end + 1:
            merged[-1] = (prev_start, max(prev_end, end))
        else:
            merged.append((start, end))
    return merged


def _subtract_intervals(
    interval: tuple[int, int],
    blocked: Sequence[tuple[int, int]],
) -> list[tuple[int, int]]:
    """Returns inclusive sub-intervals of ``interval`` not covered by ``blocked``."""
    if not blocked:
        return [interval]
    remaining: list[tuple[int, int]] = []
    cur_start, end = interval
    for b_start, b_end in merge_port_intervals(blocked):
        if b_end < cur_start:
            continue
        if b_start > end:
            break
        if b_start > cur_start:
            remaining.append((cur_start, b_start - 1))
        cur_start = max(cur_start, b_end + 1)
        if cur_start > end:
            break
    if cur_start <= end:
        remaining.append((cur_start, end))
    return remaining


@dataclass(frozen=True, slots=True)
class HostFirewallPolicy:
    """Immutable summary of the target host's active firewall backend and rules."""

    backend: Literal["firewalld", "ufw", "raw", "none"]
    active: bool
    explicitly_disabled: bool = False
    permission_denied: bool = False
    denied_paths: tuple[str, ...] = ()
    raw_units: tuple[str, ...] = ()
    ports: Mapping[str | None, Mapping[str, tuple[tuple[int, int], ...]]] = field(
        default_factory=lambda: MappingProxyType({})
    )
    implicit_global_ports: Mapping[str, tuple[tuple[int, int], ...]] = field(
        default_factory=lambda: MappingProxyType({})
    )
    trusted_interfaces: tuple[str, ...] = ()
    allow_ping: bool | None = None
    reject_packets: bool | None = None
    log_refused_packets: bool | None = None
    log_refused_unicasts_only: bool | None = None
    warnings: tuple[FirewallWarning, ...] = ()

    def allows_globally(self, proto: str, start: int, end: int | None = None) -> bool:
        """Returns True if the host firewall allows the full port range globally.

        Uses interval union so adjacent or overlapping rules (e.g. ``1714-1740``
        plus ``1741-1764``) satisfy range checks. When no restrictive firewall is
        active, all ports are considered globally allowed.
        """
        resolved_end = start if end is None else end
        if start > resolved_end:
            return False
        if not self.active:
            return True

        key = proto.lower()
        intervals: list[tuple[int, int]] = []
        intervals.extend(self.ports.get(None, {}).get(key, ()))
        intervals.extend(self.implicit_global_ports.get(key, ()))
        if not intervals:
            return False

        for merged_start, merged_end in merge_port_intervals(intervals):
            if merged_start <= start and resolved_end <= merged_end:
                return True
        return False


class _RuleCollector:
    def __init__(self) -> None:
        self.ports: dict[str | None, dict[str, set[tuple[int, int]]]] = {}
        self.implicit_global: dict[str, set[tuple[int, int]]] = {}
        self.trusted: set[str] = set()

    def add(self, proto: str, start: int, end: int, iface: str | None = None) -> None:
        if proto in ("tcp", "udp") and iface != "lo":
            self.ports.setdefault(iface, {}).setdefault(proto, set()).add((start, end))

    def add_implicit_global(self, proto: str, start: int, end: int) -> None:
        if proto in ("tcp", "udp"):
            self.implicit_global.setdefault(proto, set()).add((start, end))

    def trust(self, iface: str) -> None:
        # NixOS trusts loopback unconditionally, so omit lo from trustedInterfaces.
        if iface != "lo":
            self.trusted.add(iface)

    def freeze_ports(
        self,
    ) -> Mapping[str | None, Mapping[str, tuple[tuple[int, int], ...]]]:
        return MappingProxyType(
            {
                iface: MappingProxyType(
                    {proto: tuple(sorted(specs)) for proto, specs in by_proto.items()}
                )
                for iface, by_proto in sorted(
                    self.ports.items(), key=lambda kv: (kv[0] is not None, kv[0] or "")
                )
            }
        )

    def freeze_implicit(self) -> Mapping[str, tuple[tuple[int, int], ...]]:
        return MappingProxyType(
            {
                proto: tuple(sorted(specs))
                for proto, specs in self.implicit_global.items()
            }
        )


def _first_existing_path(
    context: SystemContext, candidates: Sequence[str]
) -> str | None:
    for path in candidates:
        with context.capture_permission_denials() as denials:
            if context.is_symlink(path) or denials:
                return path
            if context.path_exists(path) or denials:
                return path
    return None


def _format_source_entry(entry: dict[str, str]) -> str:
    if "address" in entry:
        return entry["address"]
    return ", ".join(f"{k}={v}" for k, v in sorted(entry.items()))


def _collect_firewalld_zone_warnings(
    zone_name: str,
    zone: dict[str, Any],
    zone_path: str | None,
    warnings: list[FirewallWarning],
) -> None:
    sources = zone.get("sources") or []
    if sources:
        formatted = ", ".join(_format_source_entry(s) for s in sources)
        warnings.append(
            FirewallWarning(
                code="firewall.skipped_rule",
                message=(
                    f"firewalld zone '{zone_name}' has source bindings ({formatted}) "
                    "that cannot be represented in networking.firewall"
                ),
                path=zone_path,
                hint="Translate source-scoped rules manually via networking.firewall.extraCommands or networking.nftables.",
            )
        )
    rich_rules = zone.get("rich_rules") or []
    if rich_rules:
        noun = "rich rule" if len(rich_rules) == 1 else "rich rules"
        warnings.append(
            FirewallWarning(
                code="firewall.skipped_rule",
                message=(
                    f"firewalld zone '{zone_name}' has {len(rich_rules)} {noun} "
                    "that cannot be represented in networking.firewall"
                ),
                path=zone_path,
                hint="Translate rich rules manually via networking.firewall.extraCommands or networking.nftables.",
            )
        )


def _read_firewalld_policy(
    context: SystemContext,
    kv_reader: ConfigReader,
    denied: list[str],
) -> HostFirewallPolicy:
    conf = kv_reader.read_first([FIREWALLD_CONF_PATH])
    default_zone_name = str(conf.get("DefaultZone", "")).strip() or "public"
    zone_reader = ConfigReader(context, parse_firewalld_zone, normalize=False)
    default_zone_candidates = [
        f"{d}/zones/{default_zone_name}.xml" for d in FIREWALLD_DIRS
    ]
    default_zone_path = _first_existing_path(context, default_zone_candidates)
    default_zone = (
        zone_reader.read_first([default_zone_path])
        if default_zone_path is not None
        else {}
    )

    # Default zone target ACCEPT (e.g. trusted) allows all inbound traffic, matching
    # an unfirewalled host in NixOS — only trust it when higher-precedence files were readable.
    if not denied and default_zone.get("target") == "ACCEPT":
        trusted_warnings: list[FirewallWarning] = []
        _collect_firewalld_zone_warnings(
            default_zone_name, default_zone, default_zone_path, trusted_warnings
        )
        for zone_path in context.list_files(FIREWALLD_ETC_ZONES_DIR, suffix=".xml"):
            base = posixpath.basename(zone_path)
            if base in (".xml", f"{default_zone_name}.xml"):
                continue
            zone = zone_reader.read_config(zone_path)
            zone_name = base.removesuffix(".xml")
            interfaces = zone.get("interfaces", [])
            sources = zone.get("sources", [])
            if (interfaces or sources) and zone.get("target") != "ACCEPT":
                trusted_warnings.append(
                    FirewallWarning(
                        code="firewall.skipped_rule",
                        message=(
                            f"firewalld default zone '{default_zone_name}' is ACCEPT, "
                            f"so bound restrictive zone '{zone_name}' cannot be represented "
                            "with networking.firewall.enable = false"
                        ),
                        path=zone_path,
                        hint="Configure per-interface restrictions manually if needed.",
                    )
                )
        return HostFirewallPolicy(
            backend="firewalld",
            active=False,
            explicitly_disabled=True,
            warnings=tuple(trusted_warnings),
        )

    service_reader = ConfigReader(context, parse_firewalld_service, normalize=False)
    service_cache: dict[str, list[dict[str, Any]]] = {}

    def _resolve_service(name: str, visiting: set[str]) -> list[dict[str, Any]]:
        # NixOS opens UDP 546 for DHCPv6 automatically, so skip firewalld's entry.
        if name == "dhcpv6-client" or name in visiting:
            return []
        if name not in service_cache:
            visiting.add(name)
            parsed = service_reader.read_first(
                [f"{d}/services/{name}.xml" for d in FIREWALLD_DIRS]
            )
            ports = list(parsed.get("ports", []))
            for inc in parsed.get("includes", []):
                ports.extend(_resolve_service(inc, visiting))
            visiting.discard(name)
            service_cache[name] = ports
        return service_cache[name]

    rules = _RuleCollector()
    warnings: list[FirewallWarning] = []

    def _add_zone_ports(zone: dict[str, Any], iface: str | None = None) -> None:
        entries = list(zone.get("ports", []))
        for svc in zone.get("services", []):
            entries.extend(_resolve_service(svc, set()))
        for entry in entries:
            rules.add(entry["protocol"], entry["start"], entry["end"], iface)

    _add_zone_ports(default_zone)
    _collect_firewalld_zone_warnings(
        default_zone_name, default_zone, default_zone_path, warnings
    )

    target = default_zone.get("target")
    reject_packets = True if target == "%%REJECT%%" else None
    allow_ping = (
        False
        if target in ("%%REJECT%%", "DROP")
        or (
            ("echo-request" in default_zone.get("icmp_blocks", ()))
            != bool(default_zone.get("icmp_block_inversion"))
        )
        else None
    )

    log_denied = str(conf.get("LogDenied", "")).strip().lower()
    log_refused_packets = True if log_denied in ("unicast", "all") else None
    log_refused_unicasts_only = False if log_denied == "all" else None

    for zone_path in context.list_files(FIREWALLD_ETC_ZONES_DIR, suffix=".xml"):
        base = posixpath.basename(zone_path)
        if base in (".xml", f"{default_zone_name}.xml"):
            continue
        zone = zone_reader.read_config(zone_path)
        zone_name = base.removesuffix(".xml")
        interfaces = zone.get("interfaces", [])
        if interfaces or zone.get("sources"):
            _collect_firewalld_zone_warnings(zone_name, zone, zone_path, warnings)
        for iface in interfaces:
            if zone.get("target") == "ACCEPT":
                rules.trust(iface)
            else:
                _add_zone_ports(zone, iface)

    return HostFirewallPolicy(
        backend="firewalld",
        active=True,
        permission_denied=bool(denied),
        denied_paths=tuple(denied),
        ports=rules.freeze_ports(),
        trusted_interfaces=tuple(sorted(rules.trusted)),
        allow_ping=allow_ping,
        reject_packets=reject_packets,
        log_refused_packets=log_refused_packets,
        log_refused_unicasts_only=log_refused_unicasts_only,
        warnings=tuple(warnings),
    )


def _ufw_unrestricted(r: dict[str, Any]) -> bool:
    # Only match any-source/destination rules so scoped UFW rules aren't widened
    # into global NixOS allowed*Ports entries.
    return (
        r["table"] == "filter"
        and not r["negated"]
        and r["source"] in UFW_ANY_ADDRESSES
        and r["destination"] in UFW_ANY_ADDRESSES
    )


def _describe_ufw_rule(r: dict[str, Any]) -> str:
    proto = r["protocol"] or "any"
    if r["dports"]:
        ports_str = ",".join(str(s) if s == e else f"{s}:{e}" for s, e in r["dports"])
        head = f"{proto}/{ports_str}"
    else:
        head = proto

    details: list[str] = []
    if r["source"] not in UFW_ANY_ADDRESSES:
        details.append(f"from {r['source']}")
    if r["destination"] not in UFW_ANY_ADDRESSES:
        details.append(f"to {r['destination']}")
    if r["in_interface"]:
        details.append(f"in {r['in_interface']}")
    if r["out_interface"]:
        details.append(f"out {r['out_interface']}")
    if r["sports"]:
        sports_str = ",".join(str(s) if s == e else f"{s}:{e}" for s, e in r["sports"])
        details.append(f"sport {sports_str}")
    if r["negated"]:
        details.append("negated")
    extra_mods = sorted(set(r["modules"]) - {"tcp", "udp", "multiport", "comment"})
    if extra_mods:
        details.append(f"modules={','.join(extra_mods)}")

    return f"{head} ({', '.join(details)})" if details else head


def _scan_ufw_before_rules(
    rules_reader: ConfigReader,
    rules: _RuleCollector,
    *,
    ipv6_enabled: bool = True,
) -> bool:
    # UFW permits ICMP echo-request and multicast mDNS in before.rules/before6.rules
    # by default; inspect them for allowPing and implicit Avahi mDNS allowance.
    found_before = False
    blocks_ping: bool | None = None
    mdns_verdicts: list[str] = []

    before_targets = [(UFW_BEFORE_RULES_PATH, "ufw-before-input")]
    if ipv6_enabled:
        before_targets.append((UFW_BEFORE6_RULES_PATH, "ufw6-before-input"))

    for path, chain in before_targets:
        chain_seen = False
        mdns_verdict: str | None = None
        for r in rules_reader.read_first([path]).get("rules", []):
            if r["table"] != "filter" or r["chain"] != chain:
                continue
            chain_seen = True
            if path == UFW_BEFORE_RULES_PATH:
                found_before = True
                if (
                    blocks_ping is None
                    and _ufw_unrestricted(r)
                    and r["protocol"] == "icmp"
                    and r["icmp_type"] in ("echo-request", "8")
                    and r["in_interface"] is None
                    and r["out_interface"] is None
                    and not r["sports"]
                    and set(r["modules"]) <= {"icmp", "comment"}
                    and r["target"] in ("DROP", "REJECT", "ACCEPT")
                ):
                    blocks_ping = r["target"] != "ACCEPT"

            if (
                mdns_verdict is None
                and not r["negated"]
                and r["source"] in UFW_ANY_ADDRESSES
                and (
                    r["destination"] in UFW_ANY_ADDRESSES
                    or (r["destination"] or "").lower() in UFW_MDNS_DESTINATIONS
                )
                and r["in_interface"] is None
                and r["out_interface"] is None
                and not r["sports"]
                and set(r["modules"]) <= {"udp", "multiport", "comment"}
                and r["protocol"] == "udp"
                and (5353, 5353) in r["dports"]
                and r["target"] in ("ACCEPT", "DROP", "REJECT")
            ):
                mdns_verdict = "accept" if r["target"] == "ACCEPT" else "deny"

        if chain_seen:
            mdns_verdicts.append(mdns_verdict or "absent")

    # Require every present before*.rules chain to permit multicast mDNS so disabling
    # it in IPv4 before.rules is not masked by an untouched IPv6 before6.rules.
    if mdns_verdicts and all(v == "accept" for v in mdns_verdicts):
        rules.add_implicit_global("udp", 5353, 5353)

    if blocks_ping is not None:
        return blocks_ping
    return found_before


def _is_ufw_simple_rule(r: dict[str, Any]) -> bool:
    return (
        _ufw_unrestricted(r)
        and r["out_interface"] is None
        and not r["sports"]
        and set(r["modules"]) <= {"tcp", "udp", "multiport", "comment"}
    )


def _read_ufw_policy(
    context: SystemContext,
    kv_reader: ConfigReader,
    ufw_conf: dict[str, Any],
    denied: list[str],
) -> HostFirewallPolicy:
    default_conf = kv_reader.read_first([UFW_DEFAULT_PATH])
    policy_str = str(default_conf.get("DEFAULT_INPUT_POLICY", "")).strip().upper()
    if not denied and policy_str == "ACCEPT":
        return HostFirewallPolicy(
            backend="ufw",
            active=False,
            explicitly_disabled=True,
        )

    ipv6_enabled = not (
        "IPV6" in default_conf and not is_truthy(default_conf.get("IPV6"))
    )
    reject_packets = True if policy_str == "REJECT" else None
    log_refused_packets = (
        True
        if str(ufw_conf.get("LOGLEVEL", "")).strip().lower() in ("high", "full")
        else None
    )

    rules_reader = ConfigReader(context, parse_ufw_rules, normalize=False)
    rules = _RuleCollector()
    warnings: list[FirewallWarning] = []
    blocked_global: dict[str, list[tuple[int, int]]] = {}

    rule_sets = (
        UFW_USER_RULE_CANDIDATES if ipv6_enabled else UFW_USER_RULE_CANDIDATES[:1]
    )
    for candidates in rule_sets:
        rule_path = _first_existing_path(context, candidates)
        if rule_path is None:
            continue
        chain_denied: dict[str, list[tuple[int, int]]] = {}
        chain_allowed: dict[str, list[tuple[int, int]]] = {}
        for r in rules_reader.read_first([rule_path]).get("rules", []):
            if r["table"] != "filter" or r["chain"] not in (
                "ufw-user-input",
                "ufw6-user-input",
            ):
                continue

            target = r["target"]
            if target in ("DROP", "REJECT"):
                warnings.append(
                    FirewallWarning(
                        code="firewall.skipped_rule",
                        message=(
                            f"Skipped UFW {target.lower()} rule {_describe_ufw_rule(r)}; "
                            "networking.firewall only models allow rules"
                        ),
                        path=rule_path,
                        hint="Translate explicit deny/reject rules manually via networking.firewall.extraCommands or networking.nftables.",
                    )
                )
                # Track unrestricted global deny rules that precede later accepts so
                # blocked ports are not treated as globally allowed.
                if _is_ufw_simple_rule(r) and r["in_interface"] is None:
                    proto = r["protocol"]
                    protos = (
                        ("tcp", "udp")
                        if proto in (None, "all")
                        else ((proto,) if proto in ("tcp", "udp") else ())
                    )
                    spans = r["dports"] or [(1, 65535)]
                    for p in protos:
                        earlier_allows = chain_allowed.get(p, ())
                        for span in spans:
                            effective = _subtract_intervals(span, earlier_allows)
                            if effective:
                                chain_denied.setdefault(p, []).extend(effective)
                                blocked_global.setdefault(p, []).extend(effective)
                continue

            if target not in ("ACCEPT", "ufw-user-limit-accept"):
                continue

            if not _is_ufw_simple_rule(r):
                warnings.append(
                    FirewallWarning(
                        code="firewall.skipped_rule",
                        message=(
                            f"Skipped scoped UFW allow rule {_describe_ufw_rule(r)}; "
                            "networking.firewall only models global and per-interface allow rules"
                        ),
                        path=rule_path,
                        hint="Translate scoped rules manually via networking.firewall.extraCommands or networking.nftables.",
                    )
                )
                continue

            iface, proto, dports = r["in_interface"], r["protocol"], r["dports"]
            if iface and proto in (None, "all") and not dports:
                rules.trust(iface)
            elif proto in ("tcp", "udp") and dports:
                for start, end in dports:
                    if iface is None:
                        for eff_s, eff_e in _subtract_intervals(
                            (start, end), chain_denied.get(proto, ())
                        ):
                            rules.add(proto, eff_s, eff_e, None)
                            chain_allowed.setdefault(proto, []).append((eff_s, eff_e))
                    else:
                        rules.add(proto, start, end, iface)
            else:
                warnings.append(
                    FirewallWarning(
                        code="firewall.skipped_rule",
                        message=(
                            f"Skipped non-translatable UFW allow rule {_describe_ufw_rule(r)}; "
                            "networking.firewall only models global and per-interface TCP/UDP port allow rules"
                        ),
                        path=rule_path,
                        hint="Translate broad protocol rules manually via networking.firewall.extraCommands or networking.nftables.",
                    )
                )

    # Apply cross-family unrestricted global denies (e.g. IPv4 deny vs IPv6 allow)
    # so NixOS does not open a port globally when one family explicitly blocked it.
    if blocked_global and None in rules.ports:
        for proto, blocks in blocked_global.items():
            existing = rules.ports[None].get(proto)
            if not existing:
                continue
            adjusted: set[tuple[int, int]] = set()
            for span in existing:
                adjusted.update(_subtract_intervals(span, blocks))
            if adjusted:
                rules.ports[None][proto] = adjusted
            else:
                rules.ports[None].pop(proto, None)
        if not rules.ports[None]:
            rules.ports.pop(None, None)

    allow_ping = (
        False
        if _scan_ufw_before_rules(rules_reader, rules, ipv6_enabled=ipv6_enabled)
        else None
    )

    return HostFirewallPolicy(
        backend="ufw",
        active=True,
        permission_denied=bool(denied),
        denied_paths=tuple(denied),
        ports=rules.freeze_ports(),
        implicit_global_ports=rules.freeze_implicit(),
        trusted_interfaces=tuple(sorted(rules.trusted)),
        allow_ping=allow_ping,
        reject_packets=reject_packets,
        log_refused_packets=log_refused_packets,
        warnings=tuple(warnings),
    )


def read_host_firewall_policy(context: SystemContext) -> HostFirewallPolicy:
    """Reads and caches the target host's firewall state and rules from ``context``."""
    kv_reader = ConfigReader(context, parse_kv, normalize=False)

    # Probe systemd unit state in a separate isolated frame so first-access systemctl
    # scans of unrelated restricted unit directories cannot taint firewall denied_paths.
    with context.capture_permission_denials(isolate=True):
        firewalld_enabled = context.systemctl.is_enabled(FIREWALLD_UNIT)
        ufw_unit_enabled = context.systemctl.is_enabled(UFW_UNIT)
        raw_units = tuple(
            unit for unit in RAW_FIREWALL_UNITS if context.systemctl.is_enabled(unit)
        )
        unit_disabled_or_masked = any(
            context.systemctl.is_disabled(u) or context.systemctl.is_masked(u)
            for u in (FIREWALLD_UNIT, UFW_UNIT)
        )

    # Isolate denial capture so service scanners inspecting context.firewall do not
    # inherit raw firewall file denials as their own permission-denied paths; elevation
    # prompts still run normally when sudo state is unknown.
    with context.capture_permission_denials(isolate=True) as denied:
        if firewalld_enabled:
            return _read_firewalld_policy(context, kv_reader, denied)

        ufw_conf: dict[str, Any] = {}
        ufw_enabled = False
        if ufw_unit_enabled or (not raw_units and not unit_disabled_or_masked):
            ufw_conf = kv_reader.read_first([UFW_CONF_PATH])
            ufw_enabled = is_truthy(ufw_conf.get("ENABLED"))

        if ufw_unit_enabled and denied:
            return HostFirewallPolicy(
                backend="ufw",
                active=True,
                permission_denied=True,
                denied_paths=tuple(denied),
            )

        if ufw_unit_enabled and ufw_enabled:
            return _read_ufw_policy(context, kv_reader, ufw_conf, denied)

        if raw_units:
            units_str = ", ".join(raw_units)
            return HostFirewallPolicy(
                backend="raw",
                active=True,
                raw_units=raw_units,
                warnings=(
                    FirewallWarning(
                        code="firewall.raw_backend",
                        message=(
                            f"Active raw firewall unit(s) ({units_str}) cannot be "
                            "translated automatically into networking.firewall"
                        ),
                        hint="Migrate custom nftables/iptables rules manually and verify openFirewall settings.",
                    ),
                ),
            )

        # Mark explicitly disabled only when firewalld/UFW is explicitly disabled or
        # masked, avoiding false disables on minimal containers.
        disabled = (
            "ENABLED" in ufw_conf and not ufw_enabled
        ) or unit_disabled_or_masked
        return HostFirewallPolicy(
            backend="none",
            active=False,
            explicitly_disabled=disabled,
        )


def apply_open_firewall(
    mod: NixModule,
    context: SystemContext,
    ports: Sequence[PortClaim],
    *,
    attr: str = "openFirewall",
    diagnostics: Diagnostics | None = None,
) -> None:
    """Reconciles a module's default-true ``openFirewall`` option against host firewall policy.

    Validates ``attr`` is a declared field on ``mod._fields``. When host firewall
    rules are unreadable, keeps the default ``openFirewall = true`` and emits a
    single ``WARNING`` diagnostic. When a restrictive host firewall is active and
    does not globally allow all ``ports``, sets ``setattr(mod, attr, False)`` and
    claims nothing; otherwise claims ``*ports`` for ``networking.firewall`` deduplication.
    """
    field_names = {f.name for f in mod._fields}
    if attr not in field_names:
        raise ValueError(f"{type(mod).__name__} has no declared option field {attr!r}")
    mod._check_mutable()

    if not ports:
        return

    policy = context.firewall
    if policy.permission_denied:
        paths = (
            ", ".join(policy.denied_paths)
            if policy.denied_paths
            else "host firewall rules"
        )
        msg = (
            f"Could not read host firewall rules ({paths}); "
            f"leaving {attr} at its NixOS default"
        )
        logger.warning("%s: %s", mod.prefix or type(mod).__name__, msg)
        if diagnostics is not None:
            diagnostics.warn(
                "firewall.permission_denied",
                msg,
                path=policy.denied_paths[0] if policy.denied_paths else None,
                hint="Re-run with sudo to verify host firewall rules.",
            )
        mod.claim(*ports)
        return

    if policy.active and not all(
        policy.allows_globally(p.proto, p.start, p.end) for p in ports
    ):
        setattr(mod, attr, False)
        return

    mod.claim(*ports)
