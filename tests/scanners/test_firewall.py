import json
from collections.abc import Callable
from pathlib import Path

import pytest
from nix_scribe_tools.eval import NixEvalResult
from nix_scribe_tools.eval.nix_expr import (
    escape_nix_string,
    resolve_nixpkgs_path,
    run_nix_instantiate_eval,
)

from nix_scribe.export.classic import ClassicExporter
from nix_scribe.export.exporter import ExportOptions, ModularizationLevel
from nix_scribe.lib.claims import ClaimRegistry, PortClaim
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.diagnostics import Diagnostics
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.scanner import ScannerPhase
from nix_scribe.lib.state import ScanStatus
from nix_scribe.nixscribe import NixScribe
from nix_scribe.scanners.networking.firewall import firewall
from nix_scribe.scanners.programs.kdeconnect import kdeconnect
from nix_scribe.scanners.programs.localsend import localsend
from nix_scribe.scanners.services.avahi import avahi
from nix_scribe.scanners.services.cloudflare_warp import cloudflare_warp
from nix_scribe.scanners.services.openssh import openssh

SSH_SERVICE_XML = """\
<?xml version="1.0" encoding="utf-8"?>
<service>
  <short>SSH</short>
  <port protocol="tcp" port="22"/>
</service>
"""

HTTP_SERVICE_XML = """\
<?xml version="1.0" encoding="utf-8"?>
<service>
  <short>WWW (HTTP)</short>
  <port protocol="tcp" port="80"/>
</service>
"""

HTTPS_SERVICE_XML = """\
<?xml version="1.0" encoding="utf-8"?>
<service>
  <short>Secure WWW (HTTPS)</short>
  <port protocol="tcp" port="443"/>
</service>
"""

DHCPV6_CLIENT_SERVICE_XML = """\
<?xml version="1.0" encoding="utf-8"?>
<service>
  <short>DHCPv6 Client</short>
  <port protocol="udp" port="546"/>
  <destination ipv6="fe80::/64"/>
</service>
"""

SAMBA_CLIENT_SERVICE_XML = """\
<?xml version="1.0" encoding="utf-8"?>
<service>
  <short>Samba Client</short>
  <port protocol="udp" port="137"/>
  <port protocol="udp" port="138"/>
</service>
"""

SAMBA_SERVICE_XML = """\
<?xml version="1.0" encoding="utf-8"?>
<service>
  <short>Samba</short>
  <port protocol="tcp" port="139"/>
  <port protocol="tcp" port="445"/>
  <include service="samba-client"/>
</service>
"""

STOCK_UFW_BEFORE_RULES = """\
*filter
:ufw-before-input - [0:0]
:ufw-before-output - [0:0]
:ufw-before-forward - [0:0]
:ufw-not-local - [0:0]

-A ufw-before-input -i lo -j ACCEPT
-A ufw-before-input -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT
-A ufw-before-input -p icmp --icmp-type destination-unreachable -j ACCEPT
-A ufw-before-input -p icmp --icmp-type time-exceeded -j ACCEPT
-A ufw-before-input -p icmp --icmp-type parameter-problem -j ACCEPT
-A ufw-before-input -p icmp --icmp-type echo-request -j ACCEPT
-A ufw-before-input -p udp --sport 67 --dport 68 -j ACCEPT
-A ufw-before-input -p udp -d 224.0.0.251 --dport 5353 -j ACCEPT
COMMIT
"""


def _install_unit(root: Path, unit: str, *, enabled: bool = False) -> None:
    unit_dir = root / "usr" / "lib" / "systemd" / "system"
    unit_dir.mkdir(parents=True, exist_ok=True)
    (unit_dir / unit).write_text(f"[Unit]\nDescription={unit}\n", encoding="utf-8")

    if enabled:
        wants_dir = root / "etc" / "systemd" / "system" / "multi-user.target.wants"
        wants_dir.mkdir(parents=True, exist_ok=True)
        (wants_dir / unit).symlink_to(f"/usr/lib/systemd/system/{unit}")


def _mask_unit(root: Path, unit: str) -> None:
    etc_systemd = root / "etc" / "systemd" / "system"
    etc_systemd.mkdir(parents=True, exist_ok=True)
    (etc_systemd / unit).symlink_to("/dev/null")


def _write_file(root: Path, guest_path: str, content: str) -> None:
    target = root / guest_path.lstrip("/")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")


def _install_common_firewalld_services(root: Path) -> None:
    _write_file(root, "/usr/lib/firewalld/services/ssh.xml", SSH_SERVICE_XML)
    _write_file(root, "/usr/lib/firewalld/services/http.xml", HTTP_SERVICE_XML)
    _write_file(root, "/usr/lib/firewalld/services/https.xml", HTTPS_SERVICE_XML)
    _write_file(
        root,
        "/usr/lib/firewalld/services/dhcpv6-client.xml",
        DHCPV6_CLIENT_SERVICE_XML,
    )
    _write_file(
        root,
        "/usr/lib/firewalld/services/samba-client.xml",
        SAMBA_CLIENT_SERVICE_XML,
    )
    _write_file(root, "/usr/lib/firewalld/services/samba.xml", SAMBA_SERVICE_XML)


def test_firewall_scanner_empty_root_returns_none(tmp_path: Path) -> None:
    assert firewall.scan(SystemContext(tmp_path)) is None


def test_firewall_scanner_firewalld_default_and_extra_zones(tmp_path: Path) -> None:
    _install_unit(tmp_path, "firewalld.service", enabled=True)
    _install_common_firewalld_services(tmp_path)

    _write_file(
        tmp_path,
        "/etc/firewalld/firewalld.conf",
        "DefaultZone=public\nLogDenied=unicast\n",
    )
    _write_file(
        tmp_path,
        "/etc/firewalld/zones/public.xml",
        """\
<?xml version="1.0" encoding="utf-8"?>
<zone>
  <short>Public</short>
  <service name="ssh"/>
  <service name="http"/>
  <service name="https"/>
  <service name="dhcpv6-client"/>
  <port port="8080" protocol="tcp"/>
  <port port="60000-61000" protocol="udp"/>
  <port port="5353" protocol="udp"/>
  <port port="1234" protocol="sctp"/>
</zone>
""",
    )
    _write_file(
        tmp_path,
        "/etc/firewalld/zones/trusted.xml",
        """\
<?xml version="1.0" encoding="utf-8"?>
<zone target="ACCEPT">
  <interface name="lo"/>
  <interface name="docker0"/>
  <interface name="wg0"/>
</zone>
""",
    )
    _write_file(
        tmp_path,
        "/etc/firewalld/zones/internal.xml",
        """\
<?xml version="1.0" encoding="utf-8"?>
<zone>
  <interface name="eth1"/>
  <service name="samba"/>
  <port port="8000-8010" protocol="tcp"/>
</zone>
""",
    )
    _write_file(
        tmp_path,
        "/etc/firewalld/zones/home.xml",
        """\
<?xml version="1.0" encoding="utf-8"?>
<zone>
  <port port="9999" protocol="tcp"/>
</zone>
""",
    )
    _write_file(
        tmp_path,
        "/etc/firewalld/zones/internal.xml.old",
        """\
<?xml version="1.0" encoding="utf-8"?>
<zone>
  <interface name="eth2"/>
  <port port="7777" protocol="tcp"/>
</zone>
""",
    )

    mod = firewall.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.allowedTCPPorts == [22, 80, 443, 8080]
    assert mod.allowedTCPPortRanges == []
    assert mod.allowedUDPPorts == [5353]
    assert mod.allowedUDPPortRanges == [{"from": 60000, "to": 61000}]
    assert mod.trustedInterfaces == ["docker0", "wg0"]
    assert list(mod.interfaces) == ["eth1"]
    assert mod.interfaces["eth1"].allowedTCPPorts == [139, 445]
    assert mod.interfaces["eth1"].allowedTCPPortRanges == [{"from": 8000, "to": 8010}]
    assert mod.interfaces["eth1"].allowedUDPPorts == [137, 138]
    assert mod.allowPing is None
    assert mod.rejectPackets is None
    assert mod.logRefusedPackets is True
    assert mod.logRefusedUnicastsOnly is None
    assert mod.resolve_claims() == {"iptables", "firewalld"}

    cfg = emit_config(mod, source="networking.firewall", prefix=mod.prefix)
    assert cfg.get(("networking", "firewall", "enable")).value is True
    assert cfg.get(("networking", "firewall", "allowedTCPPorts")).value == [
        22,
        80,
        443,
        8080,
    ]
    assert cfg.get(("networking", "firewall", "allowedUDPPortRanges")).value == [
        {"from": 60000, "to": 61000}
    ]
    assert cfg.get(("networking", "firewall", "trustedInterfaces")).value == [
        "docker0",
        "wg0",
    ]
    assert cfg.get(
        ("networking", "firewall", "interfaces", "eth1", "allowedTCPPorts")
    ).value == [139, 445]
    assert cfg.get(("networking", "firewall", "allowPing")) is None


def test_firewall_scanner_firewalld_fedora_workstation_symlink_and_etc_service_override(
    tmp_path: Path,
) -> None:
    _install_unit(tmp_path, "firewalld.service", enabled=True)
    _install_common_firewalld_services(tmp_path)

    _write_file(
        tmp_path,
        "/etc/firewalld/firewalld-workstation.conf",
        "DefaultZone=FedoraWorkstation\nLogDenied=all\n",
    )
    (tmp_path / "etc" / "firewalld" / "firewalld.conf").symlink_to(
        "firewalld-workstation.conf"
    )
    _write_file(
        tmp_path,
        "/usr/lib/firewalld/zones/FedoraWorkstation.xml",
        """\
<?xml version="1.0" encoding="utf-8"?>
<zone>
  <service name="dhcpv6-client"/>
  <service name="ssh"/>
  <port protocol="tcp" port="1025-65535"/>
  <port protocol="udp" port="1025-65535"/>
</zone>
""",
    )
    _write_file(
        tmp_path,
        "/etc/firewalld/services/ssh.xml",
        """\
<?xml version="1.0" encoding="utf-8"?>
<service>
  <port protocol="tcp" port="2222"/>
</service>
""",
    )

    mod = firewall.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.allowedTCPPorts == [2222]
    assert mod.allowedTCPPortRanges == [{"from": 1025, "to": 65535}]
    assert mod.allowedUDPPortRanges == [{"from": 1025, "to": 65535}]
    assert mod.logRefusedPackets is True
    assert mod.logRefusedUnicastsOnly is False


def test_firewall_scanner_firewalld_block_drop_and_icmp_block(tmp_path: Path) -> None:
    _install_unit(tmp_path, "firewalld.service", enabled=True)
    _write_file(tmp_path, "/etc/firewalld/firewalld.conf", "DefaultZone=block\n")
    _write_file(
        tmp_path,
        "/usr/lib/firewalld/zones/block.xml",
        '<zone target="%%REJECT%%"/>\n',
    )

    mod = firewall.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.rejectPackets is True
    assert mod.allowPing is False


def test_firewall_scanner_firewalld_drop_zone_and_dbus_alias(tmp_path: Path) -> None:
    _install_unit(tmp_path, "firewalld.service", enabled=False)
    etc_systemd = tmp_path / "etc" / "systemd" / "system"
    etc_systemd.mkdir(parents=True, exist_ok=True)
    (etc_systemd / "dbus-org.fedoraproject.FirewallD1.service").symlink_to(
        "/usr/lib/systemd/system/firewalld.service"
    )
    _write_file(tmp_path, "/etc/firewalld/firewalld.conf", "DefaultZone=drop\n")
    _write_file(
        tmp_path,
        "/usr/lib/firewalld/zones/drop.xml",
        '<zone target="DROP"/>\n',
    )

    mod = firewall.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.allowPing is False
    assert mod.rejectPackets is None


def test_firewall_scanner_firewalld_icmp_inversion_semantics(tmp_path: Path) -> None:
    _install_unit(tmp_path, "firewalld.service", enabled=True)
    _write_file(
        tmp_path,
        "/etc/firewalld/zones/public.xml",
        "<zone><icmp-block-inversion/></zone>\n",
    )

    blocked = firewall.scan(SystemContext(tmp_path))
    assert blocked is not None
    assert blocked.allowPing is False

    _write_file(
        tmp_path,
        "/etc/firewalld/zones/public.xml",
        '<zone><icmp-block-inversion/><icmp-block name="echo-request"/></zone>\n',
    )

    allowed = firewall.scan(SystemContext(tmp_path))
    assert allowed is not None
    assert allowed.allowPing is None


def test_firewall_scanner_firewalld_icmp_echo_request_blocked(tmp_path: Path) -> None:
    _install_unit(tmp_path, "firewalld.service", enabled=True)
    _write_file(
        tmp_path,
        "/etc/firewalld/zones/public.xml",
        '<zone><icmp-block name="echo-request"/></zone>\n',
    )

    mod = firewall.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.allowPing is False
    assert mod.rejectPackets is None


def test_firewall_scanner_firewalld_default_trusted_disables_firewall(
    tmp_path: Path,
) -> None:
    _install_unit(tmp_path, "firewalld.service", enabled=True)
    _write_file(tmp_path, "/etc/firewalld/firewalld.conf", "DefaultZone=trusted\n")
    _write_file(
        tmp_path,
        "/usr/lib/firewalld/zones/trusted.xml",
        '<zone target="ACCEPT"/>\n',
    )

    mod = firewall.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is False
    assert mod.resolve_claims() == set()


def test_firewall_scanner_firewalld_service_include_cycle_safe(tmp_path: Path) -> None:
    _install_unit(tmp_path, "firewalld.service", enabled=True)
    _write_file(
        tmp_path,
        "/etc/firewalld/zones/public.xml",
        '<zone><service name="a"/><service name="missing"/></zone>\n',
    )
    _write_file(
        tmp_path,
        "/etc/firewalld/services/a.xml",
        '<service><port port="8080" protocol="tcp"/><include service="b"/></service>\n',
    )
    _write_file(
        tmp_path,
        "/etc/firewalld/services/b.xml",
        '<service><port port="8443" protocol="tcp"/><include service="a"/></service>\n',
    )

    mod = firewall.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.allowedTCPPorts == [8080, 8443]


def test_firewall_scanner_ufw_active_rules_and_stock_before_rules(
    tmp_path: Path,
) -> None:
    _install_unit(tmp_path, "ufw.service", enabled=True)
    _write_file(tmp_path, "/etc/ufw/ufw.conf", "ENABLED=yes\nLOGLEVEL=low\n")
    _write_file(tmp_path, "/etc/default/ufw", 'DEFAULT_INPUT_POLICY="DROP"\n')
    _write_file(tmp_path, "/etc/ufw/before.rules", STOCK_UFW_BEFORE_RULES)
    _write_file(
        tmp_path,
        "/etc/ufw/user.rules",
        """\
*filter
:ufw-user-input - [0:0]
:ufw-user-output - [0:0]
### RULES ###

### tuple ### allow tcp 22 0.0.0.0/0 any 0.0.0.0/0 in
-A ufw-user-input -p tcp --dport 22 -j ACCEPT

### tuple ### allow tcp 80,443 0.0.0.0/0 any 0.0.0.0/0 in
-A ufw-user-input -p tcp -m multiport --dports 80,443 -j ACCEPT

### tuple ### allow udp 6000:6010 0.0.0.0/0 any 0.0.0.0/0 in
-A ufw-user-input -p udp --dport 6000:6010 -j ACCEPT

### tuple ### limit tcp 2222 0.0.0.0/0 any 0.0.0.0/0 in
-A ufw-user-input -p tcp --dport 2222 -m conntrack --ctstate NEW -m recent --set
-A ufw-user-input -p tcp --dport 2222 -j ufw-user-limit-accept

### tuple ### allow tcp 5432 0.0.0.0/0 any 192.168.1.0/24 in
-A ufw-user-input -p tcp --dport 5432 -s 192.168.1.0/24 -j ACCEPT

### tuple ### allow tcp 8080 0.0.0.0/0 any 0.0.0.0/0 in_eth1
-A ufw-user-input -i eth1 -p tcp --dport 8080 -j ACCEPT

### tuple ### allow udp 51820 0.0.0.0/0 any 0.0.0.0/0 in_eth1
-A ufw-user-input -i eth1 -p udp --dport 51820 -j ACCEPT

### tuple ### allow any any 0.0.0.0/0 any 0.0.0.0/0 in_wg0
-A ufw-user-input -i wg0 -j ACCEPT

### tuple ### deny tcp 23 0.0.0.0/0 any 0.0.0.0/0 in
-A ufw-user-input -p tcp --dport 23 -j DROP

### tuple ### allow tcp 9000 0.0.0.0/0 any 0.0.0.0/0 out
-A ufw-user-output -p tcp --dport 9000 -j ACCEPT
COMMIT
""",
    )
    _write_file(
        tmp_path,
        "/etc/ufw/user6.rules",
        """\
*filter
:ufw6-user-input - [0:0]
### RULES ###
-A ufw6-user-input -p tcp --dport 443 -j ACCEPT
-A ufw6-user-input -p udp --dport 53 -j ACCEPT
COMMIT
""",
    )

    mod = firewall.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.allowedTCPPorts == [22, 80, 443, 2222]
    assert mod.allowedTCPPortRanges == []
    assert mod.allowedUDPPorts == [53]
    assert mod.allowedUDPPortRanges == [{"from": 6000, "to": 6010}]
    assert mod.trustedInterfaces == ["wg0"]
    assert list(mod.interfaces) == ["eth1"]
    assert mod.interfaces["eth1"].allowedTCPPorts == [8080]
    assert mod.interfaces["eth1"].allowedUDPPorts == [51820]
    assert mod.allowPing is None
    assert mod.rejectPackets is None
    assert mod.logRefusedPackets is None
    assert mod.resolve_claims() == {"iptables"}


def test_firewall_scanner_ufw_ping_disabled_reject_and_high_logging(
    tmp_path: Path,
) -> None:
    _install_unit(tmp_path, "ufw.service", enabled=True)
    _write_file(tmp_path, "/etc/ufw/ufw.conf", "ENABLED=yes\nLOGLEVEL=high\n")
    _write_file(tmp_path, "/etc/default/ufw", 'DEFAULT_INPUT_POLICY="REJECT"\n')
    _write_file(
        tmp_path,
        "/etc/ufw/before.rules",
        STOCK_UFW_BEFORE_RULES.replace(
            "-A ufw-before-input -p icmp --icmp-type echo-request -j ACCEPT",
            "-A ufw-before-input -p icmp --icmp-type echo-request -j DROP",
        ),
    )

    mod = firewall.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.allowPing is False
    assert mod.rejectPackets is True
    assert mod.logRefusedPackets is True


def test_firewall_scanner_ufw_ping_commented_out_in_before_rules(
    tmp_path: Path,
) -> None:
    _install_unit(tmp_path, "ufw.service", enabled=True)
    _write_file(tmp_path, "/etc/ufw/ufw.conf", "ENABLED=yes\n")
    _write_file(
        tmp_path,
        "/etc/ufw/before.rules",
        STOCK_UFW_BEFORE_RULES.replace(
            "-A ufw-before-input -p icmp --icmp-type echo-request -j ACCEPT",
            "# -A ufw-before-input -p icmp --icmp-type echo-request -j ACCEPT",
        ),
    )

    mod = firewall.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.allowPing is False


def test_firewall_scanner_ufw_disabled_emits_enable_false(tmp_path: Path) -> None:
    _install_unit(tmp_path, "ufw.service", enabled=True)
    _write_file(tmp_path, "/etc/ufw/ufw.conf", "ENABLED=no\nLOGLEVEL=low\n")

    mod = firewall.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is False
    assert mod.resolve_claims() == set()

    cfg = emit_config(mod, source="networking.firewall", prefix=mod.prefix)
    assert cfg.get(("networking", "firewall", "enable")).value is False


def test_firewall_scanner_firewalld_disabled_or_masked_emits_enable_false(
    tmp_path: Path,
) -> None:
    _install_unit(tmp_path, "firewalld.service", enabled=False)

    mod = firewall.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is False

    _mask_unit(tmp_path, "firewalld.service")
    masked_mod = firewall.scan(SystemContext(tmp_path))
    assert masked_mod is not None
    assert masked_mod.enable is False


def test_firewall_scanner_ufw_disabled_but_nftables_enabled_returns_none(
    tmp_path: Path,
) -> None:
    _install_unit(tmp_path, "ufw.service", enabled=True)
    _write_file(tmp_path, "/etc/ufw/ufw.conf", "ENABLED=no\n")
    _install_unit(tmp_path, "nftables.service", enabled=True)

    assert firewall.scan(SystemContext(tmp_path)) is None


def test_firewall_scanner_ufw_default_accept_policy_emits_enable_false(
    tmp_path: Path,
) -> None:
    _install_unit(tmp_path, "ufw.service", enabled=True)
    _write_file(tmp_path, "/etc/ufw/ufw.conf", "ENABLED=yes\n")
    _write_file(tmp_path, "/etc/default/ufw", 'DEFAULT_INPUT_POLICY="ACCEPT"\n')

    mod = firewall.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is False
    assert mod.resolve_claims() == set()


def test_firewall_scanner_ufw_lib_fallback_trusted_dedup_and_invalid_ports(
    tmp_path: Path,
) -> None:
    _install_unit(tmp_path, "ufw.service", enabled=True)
    _write_file(tmp_path, "/etc/ufw/ufw.conf", "ENABLED=yes\n")
    _write_file(
        tmp_path,
        "/lib/ufw/user.rules",
        """\
*filter
-A ufw-user-input -p tcp --dport 8080:8080 -j ACCEPT
-A ufw-user-input -p tcp --dport 70000 -j ACCEPT
-A ufw-user-input -p tcp --dport 9000:8000 -j ACCEPT
-A ufw-user-input -i wg0 -j ACCEPT
-A ufw-user-input -i wg0 -p tcp --dport 22 -j ACCEPT
-A ufw-user-input -i eth0.10 -p tcp --dport 443 -j ACCEPT
COMMIT
""",
    )

    mod = firewall.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.allowedTCPPorts == [8080]
    assert mod.allowedTCPPortRanges == []
    assert mod.trustedInterfaces == ["wg0"]
    assert list(mod.interfaces) == ["eth0.10"]
    assert mod.interfaces["eth0.10"].allowedTCPPorts == [443]


def test_firewall_scanner_malformed_firewalld_xml_still_enables(
    tmp_path: Path,
) -> None:
    _install_unit(tmp_path, "firewalld.service", enabled=True)
    _write_file(tmp_path, "/etc/firewalld/zones/public.xml", "<zone><broken")

    mod = firewall.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.allowedTCPPorts == []


@pytest.mark.nix_eval
def test_firewall_firewalld_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _install_unit(tmp_path, "firewalld.service", enabled=True)
    _install_common_firewalld_services(tmp_path)
    _write_file(
        tmp_path,
        "/etc/firewalld/firewalld.conf",
        "DefaultZone=public\nLogDenied=all\n",
    )
    _write_file(
        tmp_path,
        "/etc/firewalld/zones/public.xml",
        """\
<?xml version="1.0" encoding="utf-8"?>
<zone>
  <service name="ssh"/>
  <service name="https"/>
  <port port="8000-8010" protocol="tcp"/>
  <port port="51820" protocol="udp"/>
  <icmp-block name="echo-request"/>
</zone>
""",
    )
    _write_file(
        tmp_path,
        "/etc/firewalld/zones/trusted.xml",
        '<zone target="ACCEPT"><interface name="wg0"/></zone>\n',
    )
    _write_file(
        tmp_path,
        "/etc/firewalld/zones/internal.xml",
        """\
<?xml version="1.0" encoding="utf-8"?>
<zone>
  <interface name="eth1"/>
  <service name="samba"/>
  <port port="9000-9005" protocol="udp"/>
</zone>
""",
    )

    mod = firewall.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok


@pytest.mark.nix_eval
def test_firewall_ufw_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _install_unit(tmp_path, "ufw.service", enabled=True)
    _write_file(tmp_path, "/etc/ufw/ufw.conf", "ENABLED=yes\nLOGLEVEL=high\n")
    _write_file(tmp_path, "/etc/default/ufw", 'DEFAULT_INPUT_POLICY="REJECT"\n')
    _write_file(
        tmp_path,
        "/etc/ufw/before.rules",
        STOCK_UFW_BEFORE_RULES.replace(
            "-A ufw-before-input -p icmp --icmp-type echo-request -j ACCEPT",
            "-A ufw-before-input -p icmp --icmp-type echo-request -j DROP",
        ),
    )
    _write_file(
        tmp_path,
        "/etc/ufw/user.rules",
        """\
*filter
-A ufw-user-input -p tcp --dport 22 -j ACCEPT
-A ufw-user-input -p udp --dport 6000:6010 -j ACCEPT
-A ufw-user-input -i eth1 -p tcp -m multiport --dports 80,443 -j ACCEPT
-A ufw-user-input -i eth0.10 -p tcp --dport 8443 -j ACCEPT
-A ufw-user-input -i docker0 -j ACCEPT
COMMIT
""",
    )

    mod = firewall.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok


@pytest.mark.nix_eval
def test_firewall_disabled_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _install_unit(tmp_path, "ufw.service", enabled=True)
    _write_file(tmp_path, "/etc/ufw/ufw.conf", "ENABLED=no\n")

    mod = firewall.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is False
    assert assert_nix_evaluates(mod).ok


def test_firewall_runs_late() -> None:
    assert firewall.phase == ScannerPhase.LATE


def test_firewall_omits_claimed_global_ports_but_keeps_interface_rules(
    tmp_path: Path,
) -> None:
    _install_unit(tmp_path, "firewalld.service", enabled=True)
    _install_common_firewalld_services(tmp_path)
    _write_file(
        tmp_path,
        "/etc/firewalld/zones/public.xml",
        """\
<?xml version="1.0" encoding="utf-8"?>
<zone>
  <service name="ssh"/>
  <service name="http"/>
  <port protocol="tcp" port="1714-1764"/>
  <port protocol="udp" port="1714-1764"/>
  <port protocol="udp" port="5353"/>
  <port protocol="udp" port="6000-6010"/>
</zone>
""",
    )
    _write_file(
        tmp_path,
        "/etc/firewalld/zones/work.xml",
        """\
<?xml version="1.0" encoding="utf-8"?>
<zone>
  <interface name="eth0"/>
  <port protocol="tcp" port="22"/>
</zone>
""",
    )

    claims = ClaimRegistry()
    claims.add(
        PortClaim("tcp", 22),
        PortClaim("tcp", 1714, 1764),
        PortClaim("udp", 1714, 1764),
        PortClaim("udp", 5353),
        by="test",
    )

    mod = firewall.scan(SystemContext(tmp_path), claims)
    assert mod is not None
    assert mod.allowedTCPPorts == [80]
    assert mod.allowedTCPPortRanges == []
    assert mod.allowedUDPPorts == []
    assert mod.allowedUDPPortRanges == [{"from": 6000, "to": 6010}]
    assert mod.interfaces["eth0"].allowedTCPPorts == [22]


def test_firewall_ufw_omits_claimed_global_ports(tmp_path: Path) -> None:
    _install_unit(tmp_path, "ufw.service", enabled=True)
    _write_file(tmp_path, "/etc/ufw/ufw.conf", "ENABLED=yes\n")
    _write_file(tmp_path, "/etc/default/ufw", 'DEFAULT_INPUT_POLICY="DROP"\n')
    _write_file(tmp_path, "/etc/ufw/before.rules", STOCK_UFW_BEFORE_RULES)
    _write_file(
        tmp_path,
        "/etc/ufw/user.rules",
        """\
*filter
-A ufw-user-input -p tcp --dport 22 -j ACCEPT
-A ufw-user-input -p tcp --dport 443 -j ACCEPT
-A ufw-user-input -p tcp --dport 1714:1764 -j ACCEPT
-A ufw-user-input -p udp --dport 1714:1764 -j ACCEPT
COMMIT
""",
    )

    claims = ClaimRegistry()
    claims.add(
        PortClaim("tcp", 22),
        PortClaim("tcp", 1714, 1764),
        PortClaim("udp", 1714, 1764),
        by="test",
    )

    mod = firewall.scan(SystemContext(tmp_path), claims)
    assert mod is not None
    assert mod.allowedTCPPorts == [443]
    assert mod.allowedTCPPortRanges == []
    assert mod.allowedUDPPortRanges == []


def test_firewall_integrates_with_kdeconnect_openssh_and_avahi(
    tmp_path: Path,
) -> None:
    _install_unit(tmp_path, "firewalld.service", enabled=True)
    _install_unit(tmp_path, "sshd.service", enabled=True)
    _install_unit(tmp_path, "avahi-daemon.service", enabled=True)
    _install_common_firewalld_services(tmp_path)
    _write_file(tmp_path, "/etc/ssh/sshd_config", "Port 2222\n")
    _write_file(
        tmp_path,
        "/etc/firewalld/zones/public.xml",
        """\
<?xml version="1.0" encoding="utf-8"?>
<zone>
  <service name="http"/>
  <service name="https"/>
  <port protocol="tcp" port="2222"/>
  <port protocol="tcp" port="1714-1764"/>
  <port protocol="udp" port="1714-1764"/>
  <port protocol="udp" port="5353"/>
</zone>
""",
    )
    bin_dir = tmp_path / "usr" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "kdeconnect-cli").touch()

    scribe = NixScribe(
        scanners={
            "networking.firewall": firewall,
            "programs.kdeconnect": kdeconnect,
            "services.openssh": openssh,
            "services.avahi": avahi,
        },
        root_path=tmp_path,
    )
    cfg = scribe.scan()

    assert cfg.get(("networking", "firewall", "allowedTCPPorts")).value == [80, 443]
    assert cfg.get(("networking", "firewall", "allowedTCPPortRanges")) is None
    assert cfg.get(("networking", "firewall", "allowedUDPPorts")) is None
    assert cfg.get(("networking", "firewall", "allowedUDPPortRanges")) is None


def test_openssh_open_firewall_false_for_all_five_restricted_scenarios(
    tmp_path: Path,
) -> None:
    # UFW subnet-scoped port 22 + global 80.
    r1 = tmp_path / "s1"
    _install_unit(r1, "ssh.service", enabled=True)
    _install_unit(r1, "ufw.service", enabled=True)
    _write_file(r1, "/etc/ufw/ufw.conf", "ENABLED=yes\n")
    _write_file(r1, "/etc/default/ufw", 'DEFAULT_INPUT_POLICY="DROP"\n')
    _write_file(
        r1,
        "/etc/ufw/user.rules",
        """\
*filter
-A ufw-user-input -p tcp --dport 22 -s 198.51.100.0/24 -j ACCEPT
-A ufw-user-input -p tcp --dport 80 -j ACCEPT
COMMIT
""",
    )
    scribe1 = NixScribe(
        scanners={"services.openssh": openssh, "networking.firewall": firewall},
        root_path=r1,
        use_sudo=False,
    )
    cfg1 = scribe1.scan()
    assert cfg1.get(("services", "openssh", "openFirewall")).value is False
    assert cfg1.get(("networking", "firewall", "allowedTCPPorts")).value == [80]
    assert any(
        d.code == "firewall.skipped_rule" and "198.51.100.0/24" in d.message
        for d in scribe1.diagnostics.warnings
    )

    # UFW wg0-scoped port 22 + global 80.
    r2 = tmp_path / "s2"
    _install_unit(r2, "ssh.service", enabled=True)
    _install_unit(r2, "ufw.service", enabled=True)
    _write_file(r2, "/etc/ufw/ufw.conf", "ENABLED=yes\n")
    _write_file(r2, "/etc/default/ufw", 'DEFAULT_INPUT_POLICY="DROP"\n')
    _write_file(
        r2,
        "/etc/ufw/user.rules",
        """\
*filter
-A ufw-user-input -i wg0 -p tcp --dport 22 -j ACCEPT
-A ufw-user-input -p tcp --dport 80 -j ACCEPT
COMMIT
""",
    )
    scribe2 = NixScribe(
        scanners={"services.openssh": openssh, "networking.firewall": firewall},
        root_path=r2,
        use_sudo=False,
    )
    cfg2 = scribe2.scan()
    assert cfg2.get(("services", "openssh", "openFirewall")).value is False
    assert cfg2.get(("networking", "firewall", "allowedTCPPorts")).value == [80]
    assert cfg2.get(
        ("networking", "firewall", "interfaces", "wg0", "allowedTCPPorts")
    ).value == [22]

    # UFW with no rule for port 22 + global 80.
    r3 = tmp_path / "s3"
    _install_unit(r3, "ssh.service", enabled=True)
    _install_unit(r3, "ufw.service", enabled=True)
    _write_file(r3, "/etc/ufw/ufw.conf", "ENABLED=yes\n")
    _write_file(r3, "/etc/default/ufw", 'DEFAULT_INPUT_POLICY="DROP"\n')
    _write_file(
        r3,
        "/etc/ufw/user.rules",
        "*filter\n-A ufw-user-input -p tcp --dport 80 -j ACCEPT\nCOMMIT\n",
    )
    scribe3 = NixScribe(
        scanners={"services.openssh": openssh, "networking.firewall": firewall},
        root_path=r3,
        use_sudo=False,
    )
    cfg3 = scribe3.scan()
    assert cfg3.get(("services", "openssh", "openFirewall")).value is False
    assert cfg3.get(("networking", "firewall", "allowedTCPPorts")).value == [80]

    # firewalld with ssh only in a source-scoped zone + http in public.
    r4 = tmp_path / "s4"
    _install_unit(r4, "sshd.service", enabled=True)
    _install_unit(r4, "firewalld.service", enabled=True)
    _install_common_firewalld_services(r4)
    _write_file(r4, "/etc/firewalld/firewalld.conf", "DefaultZone=public\n")
    _write_file(
        r4,
        "/etc/firewalld/zones/public.xml",
        '<zone><service name="http"/></zone>\n',
    )
    _write_file(
        r4,
        "/etc/firewalld/zones/mgmt.xml",
        """\
<zone>
  <source address="198.51.100.0/24"/>
  <service name="ssh"/>
</zone>
""",
    )
    scribe4 = NixScribe(
        scanners={"services.openssh": openssh, "networking.firewall": firewall},
        root_path=r4,
        use_sudo=False,
    )
    cfg4 = scribe4.scan()
    assert cfg4.get(("services", "openssh", "openFirewall")).value is False
    assert cfg4.get(("networking", "firewall", "allowedTCPPorts")).value == [80]
    assert any(
        d.code == "firewall.skipped_rule" and "198.51.100.0/24" in d.message
        for d in scribe4.diagnostics.warnings
    )

    # Raw nftables unit active.
    r5 = tmp_path / "s5"
    _install_unit(r5, "sshd.service", enabled=True)
    _install_unit(r5, "nftables.service", enabled=True)
    scribe5 = NixScribe(
        scanners={"services.openssh": openssh, "networking.firewall": firewall},
        root_path=r5,
        use_sudo=False,
    )
    cfg5 = scribe5.scan()
    assert cfg5.get(("services", "openssh", "openFirewall")).value is False
    assert cfg5.get(("networking", "firewall", "enable")) is None
    assert any(
        d.code == "firewall.raw_backend" and "nftables.service" in d.message
        for d in scribe5.diagnostics.warnings
    )


def test_openssh_multiport_partial_global_keeps_global_and_interface_rules(
    tmp_path: Path,
) -> None:
    _install_unit(tmp_path, "sshd.service", enabled=True)
    _install_unit(tmp_path, "ufw.service", enabled=True)
    _write_file(tmp_path, "/etc/ssh/sshd_config", "Port 22\nPort 2222\n")
    _write_file(tmp_path, "/etc/ufw/ufw.conf", "ENABLED=yes\n")
    _write_file(tmp_path, "/etc/default/ufw", 'DEFAULT_INPUT_POLICY="DROP"\n')
    _write_file(
        tmp_path,
        "/etc/ufw/user.rules",
        """\
*filter
-A ufw-user-input -p tcp --dport 22 -j ACCEPT
-A ufw-user-input -i wg0 -p tcp --dport 2222 -j ACCEPT
COMMIT
""",
    )

    scribe = NixScribe(
        scanners={"services.openssh": openssh, "networking.firewall": firewall},
        root_path=tmp_path,
        use_sudo=False,
    )
    cfg = scribe.scan()

    assert cfg.get(("services", "openssh", "openFirewall")).value is False
    assert cfg.get(("services", "openssh", "ports")).value == [22, 2222]
    assert cfg.get(("networking", "firewall", "allowedTCPPorts")).value == [22]
    assert cfg.get(
        ("networking", "firewall", "interfaces", "wg0", "allowedTCPPorts")
    ).value == [2222]


def test_only_openssh_respects_host_ufw_via_lazy_context_firewall(
    tmp_path: Path,
) -> None:
    _install_unit(tmp_path, "ssh.service", enabled=True)
    _install_unit(tmp_path, "ufw.service", enabled=True)
    _write_file(tmp_path, "/etc/ufw/ufw.conf", "ENABLED=yes\n")
    _write_file(tmp_path, "/etc/default/ufw", 'DEFAULT_INPUT_POLICY="DROP"\n')
    _write_file(
        tmp_path,
        "/etc/ufw/user.rules",
        "*filter\n-A ufw-user-input -p tcp --dport 22 -s 10.0.0.0/8 -j ACCEPT\nCOMMIT\n",
    )

    scribe = NixScribe(
        scanners={"services.openssh": openssh},
        root_path=tmp_path,
        use_sudo=False,
    )
    cfg = scribe.scan()

    assert cfg.get(("services", "openssh", "enable")).value is True
    assert cfg.get(("services", "openssh", "openFirewall")).value is False


def test_stock_ubuntu_ufw_before_rules_keeps_avahi_open_firewall_enabled(
    tmp_path: Path,
) -> None:
    _install_unit(tmp_path, "avahi-daemon.service", enabled=True)
    _install_unit(tmp_path, "ufw.service", enabled=True)
    _write_file(tmp_path, "/etc/ufw/ufw.conf", "ENABLED=yes\n")
    _write_file(tmp_path, "/etc/default/ufw", 'DEFAULT_INPUT_POLICY="DROP"\n')
    _write_file(tmp_path, "/etc/ufw/before.rules", STOCK_UFW_BEFORE_RULES)
    _write_file(
        tmp_path,
        "/etc/ufw/user.rules",
        "*filter\n-A ufw-user-input -p tcp --dport 80 -j ACCEPT\nCOMMIT\n",
    )

    scribe = NixScribe(
        scanners={"services.avahi": avahi, "networking.firewall": firewall},
        root_path=tmp_path,
        use_sudo=False,
    )
    cfg = scribe.scan()

    assert cfg.get(("services", "avahi", "enable")).value is True
    assert cfg.get(("services", "avahi", "openFirewall")) is None
    assert cfg.get(("networking", "firewall", "allowedTCPPorts")).value == [80]
    assert cfg.get(("networking", "firewall", "allowedUDPPorts")) is None


def test_avahi_cloudflare_warp_kdeconnect_localsend_open_firewall_behavior(
    tmp_path: Path,
) -> None:
    _install_unit(tmp_path, "avahi-daemon.service", enabled=True)
    _install_unit(tmp_path, "warp-svc.service", enabled=True)
    _install_unit(tmp_path, "ufw.service", enabled=True)
    _write_file(tmp_path, "/etc/ufw/ufw.conf", "ENABLED=yes\n")
    _write_file(tmp_path, "/etc/default/ufw", 'DEFAULT_INPUT_POLICY="DROP"\n')
    _write_file(
        tmp_path,
        "/etc/ufw/user.rules",
        "*filter\n-A ufw-user-input -p tcp --dport 443 -j ACCEPT\nCOMMIT\n",
    )
    bin_dir = tmp_path / "usr" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "kdeconnect-cli").touch()
    (bin_dir / "localsend_app").touch()

    scribe = NixScribe(
        scanners={
            "services.avahi": avahi,
            "services.cloudflare-warp": cloudflare_warp,
            "programs.kdeconnect": kdeconnect,
            "programs.localsend": localsend,
            "networking.firewall": firewall,
        },
        root_path=tmp_path,
        use_sudo=False,
    )
    cfg = scribe.scan()

    assert cfg.get(("services", "avahi", "openFirewall")).value is False
    assert cfg.get(("services", "cloudflare-warp", "openFirewall")).value is False
    assert cfg.get(("programs", "kdeconnect", "openFirewall")).value is False
    assert cfg.get(("programs", "localsend", "openFirewall")).value is False
    assert scribe.state.claims.of_type(PortClaim) == frozenset()

    # Adjacent ranges for kdeconnect satisfy interval-union coverage, keep openFirewall
    # enabled, and are deduplicated out of networking.firewall.
    _write_file(
        tmp_path,
        "/etc/ufw/user.rules",
        """\
*filter
-A ufw-user-input -p tcp --dport 443 -j ACCEPT
-A ufw-user-input -p tcp --dport 1714:1740 -j ACCEPT
-A ufw-user-input -p tcp --dport 1741:1764 -j ACCEPT
-A ufw-user-input -p udp --dport 1714:1740 -j ACCEPT
-A ufw-user-input -p udp --dport 1741:1764 -j ACCEPT
-A ufw-user-input -p udp --dport 2408 -j ACCEPT
-A ufw-user-input -p tcp --dport 53317 -j ACCEPT
-A ufw-user-input -p udp --dport 53317 -j ACCEPT
COMMIT
""",
    )
    open_scribe = NixScribe(
        scanners={
            "services.cloudflare-warp": cloudflare_warp,
            "programs.kdeconnect": kdeconnect,
            "programs.localsend": localsend,
            "networking.firewall": firewall,
        },
        root_path=tmp_path,
        use_sudo=False,
    )
    open_cfg = open_scribe.scan()
    assert open_cfg.get(("programs", "kdeconnect", "openFirewall")) is None
    assert open_cfg.get(("programs", "localsend", "openFirewall")) is None
    assert open_cfg.get(("services", "cloudflare-warp", "openFirewall")) is None
    assert open_cfg.get(("networking", "firewall", "allowedTCPPorts")).value == [443]
    assert open_cfg.get(("networking", "firewall", "allowedTCPPortRanges")) is None
    assert open_cfg.get(("networking", "firewall", "allowedUDPPorts")) is None
    assert open_cfg.get(("networking", "firewall", "allowedUDPPortRanges")) is None


def test_firewall_permission_denied_marks_scanner_and_warns_service(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_unit(tmp_path, "ssh.service", enabled=True)
    _install_unit(tmp_path, "ufw.service", enabled=True)
    _write_file(tmp_path, "/etc/ufw/ufw.conf", "ENABLED=yes\n")
    _write_file(tmp_path, "/etc/default/ufw", 'DEFAULT_INPUT_POLICY="DROP"\n')
    rules_path = tmp_path / "etc" / "ufw" / "user.rules"
    rules_path.write_text("*filter\nCOMMIT\n", encoding="utf-8")

    real_read_text = Path.read_text

    def deny_user_rules(self: Path, *args, **kwargs):
        if self == rules_path:
            raise PermissionError("denied")
        return real_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", deny_user_rules)

    scribe = NixScribe(
        scanners={"services.openssh": openssh, "networking.firewall": firewall},
        root_path=tmp_path,
        use_sudo=False,
    )
    cfg = scribe.scan()

    # OpenSSH stays configured with default openFirewall and emits a single warning.
    assert scribe.records["services.openssh"].status == ScanStatus.CONFIGURED
    assert cfg.get(("services", "openssh", "openFirewall")) is None
    ssh_warnings = [
        d for d in scribe.diagnostics.warnings if d.source == "services.openssh"
    ]
    assert len(ssh_warnings) == 1
    assert ssh_warnings[0].code == "firewall.permission_denied"

    # networking.firewall is marked PERMISSION_DENIED with one warning per denied path
    # and emits no empty firewall config.
    assert scribe.records["networking.firewall"].status == ScanStatus.PERMISSION_DENIED
    assert scribe.records["networking.firewall"].denied_paths == (
        "/etc/ufw/user.rules",
    )
    fw_warnings = [
        d for d in scribe.diagnostics.warnings if d.source == "networking.firewall"
    ]
    assert len(fw_warnings) == 1
    assert fw_warnings[0].code == "permission.denied"
    assert cfg.get(("networking", "firewall", "enable")) is None


def test_firewalld_rich_rule_emits_warning(tmp_path: Path) -> None:
    _install_unit(tmp_path, "firewalld.service", enabled=True)
    _write_file(tmp_path, "/etc/firewalld/firewalld.conf", "DefaultZone=public\n")
    _write_file(
        tmp_path,
        "/etc/firewalld/zones/public.xml",
        """\
<zone>
  <rule family="ipv4">
    <source address="10.0.0.0/8"/>
    <service name="ssh"/>
    <accept/>
  </rule>
</zone>
""",
    )
    diags = Diagnostics()
    mod = firewall.scan(SystemContext(tmp_path), diagnostics=diags)
    assert mod is not None
    assert any(
        d.code == "firewall.skipped_rule" and "rich rule" in d.message
        for d in diags.warnings
    )


@pytest.mark.nix_eval
def test_openssh_ufw_restricted_evaluates_without_global_port_22(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _install_unit(tmp_path, "ssh.service", enabled=True)
    _install_unit(tmp_path, "ufw.service", enabled=True)
    _write_file(tmp_path, "/etc/ufw/ufw.conf", "ENABLED=yes\n")
    _write_file(tmp_path, "/etc/default/ufw", 'DEFAULT_INPUT_POLICY="DROP"\n')
    _write_file(
        tmp_path,
        "/etc/ufw/user.rules",
        """\
*filter
-A ufw-user-input -p tcp --dport 22 -s 198.51.100.0/24 -j ACCEPT
-A ufw-user-input -p tcp --dport 80 -j ACCEPT
COMMIT
""",
    )

    scribe = NixScribe(
        scanners={"services.openssh": openssh, "networking.firewall": firewall},
        root_path=tmp_path,
        use_sudo=False,
    )
    cfg = scribe.scan()
    assert cfg.get(("services", "openssh", "openFirewall")).value is False
    assert cfg.get(("networking", "firewall", "allowedTCPPorts")).value == [80]
    result = assert_nix_evaluates(cfg)
    assert result.ok

    # Also verify the evaluated NixOS networking.firewall.allowedTCPPorts omits port 22.
    exported = tmp_path / "exported"
    ClassicExporter().export(
        cfg, ExportOptions(modularization=ModularizationLevel.SINGLE_FILE)
    ).write(exported)
    nixpkgs_path = resolve_nixpkgs_path()
    eval_config = escape_nix_string(
        str(nixpkgs_path / "nixos" / "lib" / "eval-config.nix")
    )
    target_mod = escape_nix_string(str((exported / "configuration.nix").resolve()))
    expr = (
        f"(import {eval_config} {{ "
        f'system = "x86_64-linux"; '
        f"modules = [ (import {target_mod}) ]; "
        f"}}).config.networking.firewall.allowedTCPPorts"
    )
    proc = run_nix_instantiate_eval(expr, json_output=True)
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout) == [80]


@pytest.mark.nix_eval
def test_all_open_firewall_services_false_evaluate_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _install_unit(tmp_path, "avahi-daemon.service", enabled=True)
    _install_unit(tmp_path, "warp-svc.service", enabled=True)
    _install_unit(tmp_path, "nftables.service", enabled=True)
    bin_dir = tmp_path / "usr" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "kdeconnect-cli").touch()
    (bin_dir / "localsend_app").touch()

    scribe = NixScribe(
        scanners={
            "services.avahi": avahi,
            "services.cloudflare-warp": cloudflare_warp,
            "programs.kdeconnect": kdeconnect,
            "programs.localsend": localsend,
        },
        root_path=tmp_path,
        use_sudo=False,
    )
    cfg = scribe.scan()
    assert cfg.get(("services", "avahi", "openFirewall")).value is False
    assert cfg.get(("services", "cloudflare-warp", "openFirewall")).value is False
    assert cfg.get(("programs", "kdeconnect", "openFirewall")).value is False
    assert cfg.get(("programs", "localsend", "openFirewall")).value is False
    # pkgs.cloudflare-warp is unfree; enable allowUnfree for toplevel evaluation.
    cfg.set_option(("nixpkgs", "config", "allowUnfree"), True, source="test")
    assert assert_nix_evaluates(cfg).ok
