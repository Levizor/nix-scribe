"""Emit NixOS networking.firewall from the cached host firewall policy.

Runs in ScannerPhase.LATE so global ports opened by default by other NixOS
modules (claimed via PortClaim) can be omitted. Reuses ``context.firewall``
(parsed once by ``lib/firewall.py``) and emits WARNING diagnostics for
unreadable rule files, raw nftables/iptables units, skipped scoped UFW rules,
and firewalld source/rich-rule entries.
"""

from typing import Any

from nix_scribe.lib.claims import ClaimRegistry, PortClaim
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.diagnostics import Diagnostics
from nix_scribe.lib.firewall import HostFirewallPolicy, merge_port_intervals
from nix_scribe.lib.scanner import Scanner, ScannerPhase
from nix_scribe.modules.nixos.networking.firewall import (
    Firewall,
    FirewallInterface,
)

firewall = Scanner("networking.firewall", phase=ScannerPhase.LATE)


def _apply_policy_ports(
    mod: Firewall,
    policy: HostFirewallPolicy,
    claimed_ports: set[tuple[str, int, int]],
) -> None:
    claimed_by_proto: dict[str, list[tuple[int, int]]] = {}
    for proto, start, end in claimed_ports:
        claimed_by_proto.setdefault(proto, []).append((start, end))
    merged_claimed = {
        proto: merge_port_intervals(ranges)
        for proto, ranges in claimed_by_proto.items()
    }

    trusted = set(policy.trusted_interfaces)
    for iface, by_proto in policy.ports.items():
        if iface in trusted:
            continue
        target: Any = mod
        if iface is not None:
            target = mod.interfaces.setdefault(iface, FirewallInterface())
        for proto, specs in by_proto.items():
            claimed_ranges = merged_claimed.get(proto, ())
            filtered = (
                [
                    (s, e)
                    for s, e in specs
                    if not any(cs <= s and e <= ce for cs, ce in claimed_ranges)
                ]
                if iface is None and claimed_ranges
                else list(specs)
            )
            tag = proto.upper()
            if singles := sorted(s for s, e in filtered if s == e):
                setattr(target, f"allowed{tag}Ports", singles)
            if ranges := [{"from": s, "to": e} for s, e in sorted(filtered) if s != e]:
                setattr(target, f"allowed{tag}PortRanges", ranges)

    if policy.trusted_interfaces:
        mod.trustedInterfaces = list(policy.trusted_interfaces)


@firewall.scanner()
def scan(
    context: SystemContext,
    claims: ClaimRegistry | None = None,
    diagnostics: Diagnostics | None = None,
) -> Firewall | None:
    policy = context.firewall

    if policy.permission_denied:
        if policy.denied_paths:
            context.record_permission_denied(*policy.denied_paths)
        elif diagnostics is not None:
            diagnostics.warn(
                "firewall.permission_denied",
                "Could not read host firewall rules; skipping firewall configuration",
                hint="Re-run with sudo to include host firewall rules.",
            )
        return None

    if diagnostics is not None:
        for warning in policy.warnings:
            diagnostics.warn(
                warning.code,
                warning.message,
                path=warning.path,
                hint=warning.hint,
            )

    if policy.backend == "raw":
        return None

    if not policy.active:
        return Firewall(enable=False) if policy.explicitly_disabled else None

    claimed_ports = (
        {
            (c.proto, c.start, c.end)
            for c in claims.of_type(PortClaim)
            if c.end is not None
        }
        if claims is not None
        else set()
    )

    mod = Firewall(enable=True)
    if policy.backend == "firewalld":
        mod.claim("iptables", "firewalld")
    elif policy.backend == "ufw":
        mod.claim("iptables")

    if policy.allow_ping is False:
        mod.allowPing = False
    if policy.reject_packets is True:
        mod.rejectPackets = True
    if policy.log_refused_packets is True:
        mod.logRefusedPackets = True
    if policy.log_refused_unicasts_only is False:
        mod.logRefusedUnicastsOnly = False

    _apply_policy_ports(mod, policy, claimed_ports)
    return mod
