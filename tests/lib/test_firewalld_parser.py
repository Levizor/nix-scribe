import xml.etree.ElementTree as ET

import pytest

from nix_scribe.lib.parsers.firewalld import (
    parse_firewalld_service,
    parse_firewalld_zone,
)

PUBLIC_ZONE_XML = """\
<?xml version="1.0" encoding="utf-8"?>
<zone>
  <short>Public</short>
  <description>For use in public areas.</description>
  <interface name="eth0"/>
  <service name="ssh"/>
  <service name="dhcpv6-client"/>
  <port port="80" protocol="tcp"/>
  <port port="6000-6010" protocol="UDP"/>
  <icmp-block name="echo-request"/>
</zone>
"""

TRUSTED_ZONE_XML = """\
<?xml version="1.0" encoding="utf-8"?>
<zone target="ACCEPT">
  <short>Trusted</short>
  <interface name="docker0"/>
  <interface name="wg0"/>
</zone>
"""

INVERSION_ZONE_XML = """\
<?xml version="1.0" encoding="utf-8"?>
<zone target="default">
  <icmp-block-inversion/>
  <icmp-block name="echo-request"/>
</zone>
"""

SAMBA_SERVICE_XML = """\
<?xml version="1.0" encoding="utf-8"?>
<service>
  <short>Samba</short>
  <description>Samba file sharing.</description>
  <port protocol="udp" port="137"/>
  <port protocol="udp" port="138"/>
  <port protocol="tcp" port="139"/>
  <port protocol="tcp" port="445"/>
  <include service="samba-client"/>
  <destination ipv4="224.0.0.251" ipv6="ff02::fb"/>
</service>
"""


def test_parse_firewalld_zone_full() -> None:
    parsed = parse_firewalld_zone(PUBLIC_ZONE_XML)

    assert parsed == {
        "target": None,
        "interfaces": ["eth0"],
        "services": ["ssh", "dhcpv6-client"],
        "ports": [
            {"protocol": "tcp", "start": 80, "end": 80},
            {"protocol": "udp", "start": 6000, "end": 6010},
        ],
        "sources": [],
        "rich_rules": [],
        "icmp_blocks": ["echo-request"],
        "icmp_block_inversion": False,
    }


def test_parse_firewalld_zone_target_and_interfaces() -> None:
    parsed = parse_firewalld_zone(TRUSTED_ZONE_XML)

    assert parsed["target"] == "ACCEPT"
    assert parsed["interfaces"] == ["docker0", "wg0"]
    assert parsed["services"] == []
    assert parsed["ports"] == []
    assert parsed["icmp_blocks"] == []
    assert parsed["icmp_block_inversion"] is False


def test_parse_firewalld_zone_icmp_inversion() -> None:
    parsed = parse_firewalld_zone(INVERSION_ZONE_XML)

    assert parsed["target"] == "default"
    assert parsed["icmp_block_inversion"] is True
    assert parsed["icmp_blocks"] == ["echo-request"]


def test_parse_firewalld_zone_ignores_incomplete_elements() -> None:
    xml = """\
    <zone>
      <interface name=""/>
      <service/>
      <port port="" protocol="tcp"/>
      <port port="80"/>
      <icmp-block name="  "/>
    </zone>
    """
    parsed = parse_firewalld_zone(xml)

    assert parsed["interfaces"] == []
    assert parsed["services"] == []
    assert parsed["ports"] == []
    assert parsed["icmp_blocks"] == []


def test_parse_firewalld_zone_sources_and_rich_rules() -> None:
    xml = """\
    <zone>
      <source address="198.51.100.0/24"/>
      <source mac="00:11:22:33:44:55"/>
      <source ipset="trusted-nets"/>
      <source/>
      <rule family="ipv4">
        <source address="10.0.0.0/8"/>
        <service name="ssh"/>
        <accept/>
      </rule>
    </zone>
    """
    parsed = parse_firewalld_zone(xml)

    assert parsed["sources"] == [
        {"address": "198.51.100.0/24"},
        {"mac": "00:11:22:33:44:55"},
        {"ipset": "trusted-nets"},
    ]
    assert len(parsed["rich_rules"]) == 1
    assert 'family="ipv4"' in parsed["rich_rules"][0]


def test_parse_firewalld_zone_invalid_root_raises() -> None:
    with pytest.raises(ValueError, match="Expected <zone>"):
        parse_firewalld_zone("<service><port port='22' protocol='tcp'/></service>")


def test_parse_firewalld_zone_malformed_xml_raises() -> None:
    with pytest.raises(ET.ParseError):
        parse_firewalld_zone("<zone><unclosed>")


def test_parse_firewalld_service_full() -> None:
    parsed = parse_firewalld_service(SAMBA_SERVICE_XML)

    assert parsed == {
        "ports": [
            {"protocol": "udp", "start": 137, "end": 137},
            {"protocol": "udp", "start": 138, "end": 138},
            {"protocol": "tcp", "start": 139, "end": 139},
            {"protocol": "tcp", "start": 445, "end": 445},
        ],
        "includes": ["samba-client"],
        "destinations": {"ipv4": "224.0.0.251", "ipv6": "ff02::fb"},
    }


def test_parse_firewalld_service_skips_protocol_only_and_invalid_ports() -> None:
    xml = """\
    <service>
      <port protocol="gre" port=""/>
      <port protocol="tcp" port="22"/>
      <port protocol="tcp" port="8080-8080"/>
      <port protocol="udp" port="70000"/>
      <port protocol="tcp" port="9000-8000"/>
      <port protocol="tcp" port="abc"/>
    </service>
    """
    parsed = parse_firewalld_service(xml)

    assert parsed["ports"] == [
        {"protocol": "tcp", "start": 22, "end": 22},
        {"protocol": "tcp", "start": 8080, "end": 8080},
    ]


def test_parse_firewalld_service_invalid_root_raises() -> None:
    with pytest.raises(ValueError, match="Expected <service>"):
        parse_firewalld_service("<zone/>")
