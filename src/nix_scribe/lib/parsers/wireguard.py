"""Format-pure parser for WireGuard wg-quick configs and networkd .netdev files."""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class WireGuardConfig:
    """Parsed wg-quick configuration preserving repeated [Peer] sections."""

    interface: dict[str, list[str]] = field(default_factory=dict)
    peers: list[dict[str, list[str]]] = field(default_factory=list)


@dataclass(frozen=True)
class WireGuardNetdev:
    """Parsed systemd-networkd WireGuard .netdev configuration."""

    netdev: dict[str, list[str]] = field(default_factory=dict)
    wireguard: dict[str, list[str]] = field(default_factory=dict)
    peers: list[dict[str, list[str]]] = field(default_factory=list)


def parse_multi_section_ini(content: str) -> list[tuple[str, dict[str, list[str]]]]:
    """Parse INI-like content preserving duplicate sections and repeated keys.

    Section names and keys are lowercased; values split on the first ``=`` so
    base64 keys containing trailing ``=`` padding remain intact.
    """
    sections: list[tuple[str, dict[str, list[str]]]] = []
    current: dict[str, list[str]] | None = None

    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith(("#", ";")):
            continue

        if line.startswith("[") and line.endswith("]"):
            name = line[1:-1].strip().lower()
            current = {}
            sections.append((name, current))
            continue

        if current is None or "=" not in line:
            continue

        raw_key, raw_value = line.split("=", 1)
        key = raw_key.strip().lower()
        if not key:
            continue
        current.setdefault(key, []).append(raw_value.strip())

    return sections


def split_wireguard_list(values: list[str]) -> list[str]:
    """Flatten comma-separated WireGuard list values across repeated directives."""
    items: list[str] = []
    for raw in values:
        for part in raw.split(","):
            entry = part.strip()
            if entry:
                items.append(entry)
    return items


def parse_wireguard(content: str) -> WireGuardConfig:
    """Parse a wg-quick / wg configuration file into interface and peer mappings."""
    interface: dict[str, list[str]] = {}
    peers: list[dict[str, list[str]]] = []

    for name, entries in parse_multi_section_ini(content):
        if name == "interface":
            for key, values in entries.items():
                interface.setdefault(key, []).extend(values)
        elif name == "peer":
            peers.append(entries)

    return WireGuardConfig(interface=interface, peers=peers)


def parse_wireguard_netdev(content: str) -> WireGuardNetdev | None:
    """Parse a systemd-networkd .netdev file if its Kind is ``wireguard``."""
    netdev: dict[str, list[str]] = {}
    wireguard: dict[str, list[str]] = {}
    peers: list[dict[str, list[str]]] = []

    for name, entries in parse_multi_section_ini(content):
        if name == "netdev":
            for key, values in entries.items():
                netdev.setdefault(key, []).extend(values)
        elif name == "wireguard":
            for key, values in entries.items():
                wireguard.setdefault(key, []).extend(values)
        elif name == "wireguardpeer":
            peers.append(entries)

    kinds = netdev.get("kind", [])
    if not kinds or kinds[-1].lower() != "wireguard":
        return None

    return WireGuardNetdev(netdev=netdev, wireguard=wireguard, peers=peers)
