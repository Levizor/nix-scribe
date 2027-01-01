import xml.etree.ElementTree as ET
from typing import Any

from nix_scribe.lib.parsers.scalars import parse_port_range


def _parse_port_element(elem: ET.Element) -> dict[str, Any] | None:
    port_raw = (elem.attrib.get("port") or "").strip()
    protocol = (elem.attrib.get("protocol") or "").strip().lower()
    if not port_raw or not protocol:
        return None
    port_range = parse_port_range(port_raw, sep="-")
    if port_range is None:
        return None
    start, end = port_range
    return {"protocol": protocol, "start": start, "end": end}


def parse_firewalld_zone(content: str) -> dict[str, Any]:
    """Parses a firewalld zone XML document into its schema fields."""
    root = ET.fromstring(content)
    if root.tag != "zone":
        raise ValueError(f"Expected <zone> root element, got <{root.tag}>")

    target = root.attrib.get("target")
    interfaces: list[str] = []
    services: list[str] = []
    ports: list[dict[str, Any]] = []
    sources: list[dict[str, str]] = []
    rich_rules: list[str] = []
    icmp_blocks: list[str] = []
    icmp_block_inversion = False

    for child in root:
        if child.tag == "interface":
            name = (child.attrib.get("name") or "").strip()
            if name:
                interfaces.append(name)
        elif child.tag == "service":
            name = (child.attrib.get("name") or "").strip()
            if name:
                services.append(name)
        elif child.tag == "port":
            entry = _parse_port_element(child)
            if entry is not None:
                ports.append(entry)
        elif child.tag == "source":
            source_entry = {
                k: v.strip()
                for k, v in child.attrib.items()
                if k in ("address", "mac", "ipset") and v and v.strip()
            }
            if source_entry:
                sources.append(source_entry)
        elif child.tag in ("rule", "rich-rule"):
            rich_rules.append(ET.tostring(child, encoding="unicode").strip())
        elif child.tag == "icmp-block":
            name = (child.attrib.get("name") or "").strip()
            if name:
                icmp_blocks.append(name)
        elif child.tag == "icmp-block-inversion":
            icmp_block_inversion = True

    return {
        "target": target.strip() if target else None,
        "interfaces": interfaces,
        "services": services,
        "ports": ports,
        "sources": sources,
        "rich_rules": rich_rules,
        "icmp_blocks": icmp_blocks,
        "icmp_block_inversion": icmp_block_inversion,
    }


def parse_firewalld_service(content: str) -> dict[str, Any]:
    """Parses a firewalld service XML document into its schema fields."""
    root = ET.fromstring(content)
    if root.tag != "service":
        raise ValueError(f"Expected <service> root element, got <{root.tag}>")

    ports: list[dict[str, Any]] = []
    includes: list[str] = []
    destinations: dict[str, str] = {}

    for child in root:
        if child.tag == "port":
            entry = _parse_port_element(child)
            if entry is not None:
                ports.append(entry)
        elif child.tag == "include":
            service = (child.attrib.get("service") or "").strip()
            if service:
                includes.append(service)
        elif child.tag == "destination":
            for family in ("ipv4", "ipv6"):
                addr = (child.attrib.get(family) or "").strip()
                if addr:
                    destinations[family] = addr

    return {
        "ports": ports,
        "includes": includes,
        "destinations": destinations,
    }
