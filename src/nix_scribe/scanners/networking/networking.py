"""Scan core host networking settings into NixOS `networking`.

Reads `/etc/hostname`, IPv6-disable sysctl keys (owned here rather than `boot.sysctl`),
static `/etc/hosts` and `/etc/resolv.conf`, `dhcpcd`/`systemd-networkd` units, and
`/etc/systemd/timesyncd.conf` NTP servers.
"""

import logging

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.ini import parse_ini
from nix_scribe.lib.parsers.kv import is_truthy, parse_kv
from nix_scribe.lib.parsers.networking import parse_hosts, parse_resolv
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.registry import Scanner
from nix_scribe.modules.nixos.boot.sysctl import SysctlClaim
from nix_scribe.modules.nixos.networking.networking import Networking

logger = logging.getLogger(__name__)

networking = Scanner("networking")

_BOILERPLATE_HOSTS: dict[str, set[str]] = {
    "127.0.0.1": {"localhost"},
    "::1": {"localhost", "ip6-localhost", "ip6-loopback"},
    "ff02::1": {"ip6-allnodes"},
    "ff02::2": {"ip6-allrouters"},
}


def _filter_hosts(
    hosts: dict[str, list[str]], hostname: str | None
) -> dict[str, list[str]]:
    # Strip NixOS-managed localhost entries, standard IPv6 distro boilerplate,
    # and Debian/Ubuntu 127.0.1.1 hostname loopback lines.
    filtered: dict[str, list[str]] = {}
    for ip, names in hosts.items():
        ignored = set(_BOILERPLATE_HOSTS.get(ip, ()))
        if hostname and ip in ("127.0.0.1", "127.0.1.1"):
            ignored.add(hostname)
        remaining = [n for n in names if n not in ignored]
        if remaining:
            filtered[ip] = remaining
    return filtered


@networking.scanner()
def scan(context: SystemContext) -> Networking | None:
    mod = Networking()

    if context.path_exists("/etc/hostname"):
        host = context.read_file("/etc/hostname").strip()
        if host:
            mod.hostName = host

    sysctl_reader = ConfigReader(context, parse_kv)
    sysctl_config = sysctl_reader.read_merge_configs_from_paths_list(
        ["/etc/sysctl.conf", "/etc/sysctl.d"]
    )
    if is_truthy(sysctl_config.get("net.ipv6.conf.all.disable_ipv6")) or is_truthy(
        sysctl_config.get("net.ipv6.conf.default.disable_ipv6")
    ):
        mod.enableIPv6 = False
        mod.claim(
            SysctlClaim("net.ipv6.conf.all.disable_ipv6"),
            SysctlClaim("net.ipv6.conf.default.disable_ipv6"),
        )

    if context.path_exists("/etc/hosts"):
        hosts_reader = ConfigReader(context, parse_hosts)
        raw_hosts = hosts_reader.read_config("/etc/hosts")
        filtered_hosts = _filter_hosts(raw_hosts, mod.hostName)
        if filtered_hosts:
            mod.hosts = {f'"{k}"': v for k, v in filtered_hosts.items()}

    if context.path_exists("/etc/resolv.conf"):
        resolv_reader = ConfigReader(context, parse_resolv)
        dns_data = resolv_reader.read_config("/etc/resolv.conf")
        # Skip resolv.conf generated dynamically by NetworkManager, systemd-resolved, or resolvconf.
        if not dns_data.get("is_dynamic", False):
            mod.nameservers = dns_data["nameservers"]
            mod.search = dns_data["search"]
            mod.domain = dns_data["domain"]

    mod.useDHCP = context.systemctl.is_enabled("dhcpcd")

    if context.systemctl.is_enabled("systemd-networkd"):
        mod.useNetworkd = True

    if context.path_exists("/etc/systemd/timesyncd.conf"):
        try:
            content = context.read_file("/etc/systemd/timesyncd.conf")
            config = parse_ini(content)
            if "Time" in config and "NTP" in config["Time"]:
                ntp_value = config["Time"]["NTP"]
                if ntp_value:
                    mod.timeServers = ntp_value.split()
        except Exception as e:
            logger.warning(f"Failed to parse /etc/systemd/timesyncd.conf: {e}")

    return mod
