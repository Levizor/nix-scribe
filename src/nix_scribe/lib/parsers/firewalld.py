import xml.etree.ElementTree as ET
from typing import Any

MIN_PORT = 0
MAX_PORT = 65535


def _parse_port_range(raw: str) -> tuple[int, int] | None:
    if "-" in raw:
        start_s, end_s = raw.split("-", 1)
        try:
            start, end = int(start_s.strip()), int(end_s.strip())
        except ValueError:
            return None
    else:
        try:
            start = end = int(raw.strip())
        except ValueError:
            return None
    if not (MIN_PORT <= start <= end <= MAX_PORT):
        return None
    return (start, end)


def _parse_port_element(elem: ET.Element) -> dict[str, Any] | None:
    port_raw = (elem.attrib.get("port") or "").strip()
    protocol = (elem.attrib.get("protocol") or "").strip().lower()
    if not port_raw or not protocol:
        return None
    port_range = _parse_port_range(port_raw)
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
