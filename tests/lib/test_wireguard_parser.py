from nix_scribe.lib.parsers.wireguard import (
    parse_multi_section_ini,
    parse_wireguard,
    parse_wireguard_netdev,
    split_wireguard_list,
)

WG_QUICK_SAMPLE = """\
# Primary WireGuard tunnel
[Interface]
PrivateKey = cHJpdmF0ZS1rZXktZXhhbXBsZS0wMTIzNDU2Nzg5MDE=
Address = 10.0.0.2/24, fd00::2/64
Address = 10.0.1.2/32
ListenPort = 51820
MTU = 1420
FwMark = 0x6e6978
Table = off

[Peer]
PublicKey = xTIBA5rboUvnH4htodjb6e697QjLERt1NAB4mZqp8Dg=
PresharedKey = rVXs/Ni9tu3oDBLS4hOyAUAa1qTWVA3loR8eL20os3I=
AllowedIPs = 10.0.0.1/32, 192.168.10.0/24
Endpoint = vpn.example.com:51820
PersistentKeepalive = 25

[Peer]
# Second peer without PSK or keepalive
PublicKey = yAnz5TF+lXXJte14tji3zlMNq+hd2rYUIgJBgB3fBmk=
AllowedIPs = 0.0.0.0/0
AllowedIPs = ::/0
"""

NETDEV_SAMPLE = """\
[NetDev]
Name=wg0
Kind=wireguard
MTUBytes=1280

[WireGuard]
PrivateKeyFile=/etc/wireguard/wg0.private
ListenPort=51821
FirewallMark=0x1234
RouteTable=100
RouteMetric=700

[WireGuardPeer]
PublicKey=xTIBA5rboUvnH4htodjb6e697QjLERt1NAB4mZqp8Dg=
PresharedKeyFile=/etc/wireguard/wg0-peer.psk
AllowedIPs=10.10.0.0/24
Endpoint=203.0.113.10:51820
PersistentKeepalive=15

[WireGuardPeer]
PublicKey=yAnz5TF+lXXJte14tji3zlMNq+hd2rYUIgJBgB3fBmk=
AllowedIPs=10.20.0.1/32
"""


def test_parse_multi_section_ini_preserves_duplicates_and_base64_equals() -> None:
    sections = parse_multi_section_ini(WG_QUICK_SAMPLE)
    assert [name for name, _ in sections] == ["interface", "peer", "peer"]
    assert sections[0][1]["privatekey"] == [
        "cHJpdmF0ZS1rZXktZXhhbXBsZS0wMTIzNDU2Nzg5MDE="
    ]
    assert sections[1][1]["publickey"] == [
        "xTIBA5rboUvnH4htodjb6e697QjLERt1NAB4mZqp8Dg="
    ]
    assert sections[2][1]["publickey"] == [
        "yAnz5TF+lXXJte14tji3zlMNq+hd2rYUIgJBgB3fBmk="
    ]


def test_split_wireguard_list() -> None:
    assert split_wireguard_list(["10.0.0.1/32, 192.168.1.0/24", "fd00::/64, "]) == [
        "10.0.0.1/32",
        "192.168.1.0/24",
        "fd00::/64",
    ]


def test_parse_wireguard_repeated_peers_and_keys() -> None:
    cfg = parse_wireguard(WG_QUICK_SAMPLE)
    assert cfg.interface["listenport"] == ["51820"]
    assert cfg.interface["address"] == ["10.0.0.2/24, fd00::2/64", "10.0.1.2/32"]
    assert len(cfg.peers) == 2
    assert cfg.peers[0]["endpoint"] == ["vpn.example.com:51820"]
    assert cfg.peers[1]["allowedips"] == ["0.0.0.0/0", "::/0"]


def test_parse_wireguard_empty() -> None:
    cfg = parse_wireguard("# empty\n\n")
    assert cfg.interface == {}
    assert cfg.peers == []


def test_parse_wireguard_netdev() -> None:
    parsed = parse_wireguard_netdev(NETDEV_SAMPLE)
    assert parsed is not None
    assert parsed.netdev["name"] == ["wg0"]
    assert parsed.wireguard["privatekeyfile"] == ["/etc/wireguard/wg0.private"]
    assert len(parsed.peers) == 2
    assert parsed.peers[0]["presharedkeyfile"] == ["/etc/wireguard/wg0-peer.psk"]


def test_parse_wireguard_netdev_ignores_other_kinds() -> None:
    bridge = "[NetDev]\nName=br0\nKind=bridge\n"
    assert parse_wireguard_netdev(bridge) is None
