from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.scanners.networking.wireguard import wireguard
from nix_scribe.tools.eval import NixEvalResult

FAKE_PRIVATE_KEY = "cHJpdmF0ZS1rZXktc2VjcmV0LTAxMjM0NTY3ODkwMTI="
FAKE_PSK = "rVXs/Ni9tu3oDBLS4hOyAUAa1qTWVA3loR8eL20os3I="

WG0_CONF = f"""\
[Interface]
PrivateKey = {FAKE_PRIVATE_KEY}
Address = 10.0.0.2/24, fd00::2/64
ListenPort = 51820
MTU = 1420
FwMark = 0x6e6978
Table = off

[Peer]
PublicKey = xTIBA5rboUvnH4htodjb6e697QjLERt1NAB4mZqp8Dg=
PresharedKey = {FAKE_PSK}
AllowedIPs = 10.0.0.1/32, 192.168.10.0/24
Endpoint = vpn.example.com:51820
PersistentKeepalive = 25

[Peer]
PublicKey = yAnz5TF+lXXJte14tji3zlMNq+hd2rYUIgJBgB3fBmk=
AllowedIPs = 0.0.0.0/0, ::/0
"""


def _enable_wg_quick(root: Path, iface: str) -> None:
    unit_dir = root / "usr" / "lib" / "systemd" / "system"
    unit_dir.mkdir(parents=True, exist_ok=True)
    unit_file = unit_dir / "wg-quick@.service"
    unit_file.write_text("[Unit]\nDescription=WireGuard via wg-quick\n")

    wants_dir = root / "etc" / "systemd" / "system" / "multi-user.target.wants"
    wants_dir.mkdir(parents=True, exist_ok=True)
    link = wants_dir / f"wg-quick@{iface}.service"
    link.symlink_to("/usr/lib/systemd/system/wg-quick@.service")


def _write_wg_conf(root: Path, iface: str, content: str) -> None:
    conf_dir = root / "etc" / "wireguard"
    conf_dir.mkdir(parents=True, exist_ok=True)
    (conf_dir / f"{iface}.conf").write_text(content, encoding="utf-8")


def test_wireguard_scanner_empty(tmp_path: Path) -> None:
    assert wireguard.scan(SystemContext(tmp_path)) is None


def test_wireguard_scanner_ignores_disabled_config(tmp_path: Path) -> None:
    _write_wg_conf(tmp_path, "wg0", WG0_CONF)
    assert wireguard.scan(SystemContext(tmp_path)) is None


def test_wireguard_scanner_wg_quick_no_inline_secrets(tmp_path: Path) -> None:
    _enable_wg_quick(tmp_path, "wg0")
    _write_wg_conf(tmp_path, "wg0", WG0_CONF)

    mod = wireguard.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.resolve_claims() == {"wireguard-tools"}

    iface = mod.interfaces["wg0"]
    assert iface.privateKeyFile == "/etc/wireguard/wg0.key"
    assert iface.ips == ["10.0.0.2/24", "fd00::2/64"]
    assert iface.listenPort == 51820
    assert iface.mtu == 1420
    assert iface.fwMark == "0x6e6978"
    assert iface.allowedIPsAsRoutes is False
    assert iface.table is None

    assert len(iface.peers) == 2
    assert iface.peers[0].publicKey == "xTIBA5rboUvnH4htodjb6e697QjLERt1NAB4mZqp8Dg="
    assert iface.peers[0].presharedKeyFile == "/etc/wireguard/wg0-peer-0.psk"
    assert iface.peers[0].allowedIPs == ["10.0.0.1/32", "192.168.10.0/24"]
    assert iface.peers[0].endpoint == "vpn.example.com:51820"
    assert iface.peers[0].persistentKeepalive == 25

    assert iface.peers[1].publicKey == "yAnz5TF+lXXJte14tji3zlMNq+hd2rYUIgJBgB3fBmk="
    assert iface.peers[1].presharedKeyFile is None
    assert iface.peers[1].allowedIPs == ["0.0.0.0/0", "::/0"]

    cfg = emit_config(mod, source="networking.wireguard", prefix=mod.prefix)
    rendered = repr(cfg.options)
    assert FAKE_PRIVATE_KEY not in rendered
    assert FAKE_PSK not in rendered
    assert cfg.get(("networking", "wireguard", "enable")).value is True


def test_wireguard_scanner_table_auto_and_custom(tmp_path: Path) -> None:
    _enable_wg_quick(tmp_path, "wg1")
    _write_wg_conf(
        tmp_path,
        "wg1",
        "[Interface]\nPrivateKey = abc=\nTable = auto\n",
    )
    _enable_wg_quick(tmp_path, "wg2")
    _write_wg_conf(
        tmp_path,
        "wg2",
        "[Interface]\nPrivateKey = def=\nTable = 100\n",
    )

    mod = wireguard.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.interfaces["wg1"].table is None
    assert mod.interfaces["wg1"].allowedIPsAsRoutes is None
    assert mod.interfaces["wg2"].table == "100"


def test_wireguard_scanner_networkd_netdev(tmp_path: Path) -> None:
    net_dir = tmp_path / "etc" / "systemd" / "network"
    net_dir.mkdir(parents=True)
    (net_dir / "40-wg0.netdev").write_text(
        """\
[NetDev]
Name=wg0
Kind=wireguard
MTUBytes=1280

[WireGuard]
PrivateKeyFile=/etc/wireguard/wg0.private
ListenPort=51821
FirewallMark=0x1234
RouteTable=200
RouteMetric=700

[WireGuardPeer]
PublicKey=xTIBA5rboUvnH4htodjb6e697QjLERt1NAB4mZqp8Dg=
PresharedKeyFile=/etc/wireguard/wg0-peer.psk
AllowedIPs=10.10.0.0/24
Endpoint=203.0.113.10:51820
PersistentKeepalive=15
""",
        encoding="utf-8",
    )
    (net_dir / "40-wg0.network").write_text(
        """\
[Match]
Name=wg0

[Network]
Address=10.10.0.2/24
""",
        encoding="utf-8",
    )

    mod = wireguard.scan(SystemContext(tmp_path))
    assert mod is not None
    iface = mod.interfaces["wg0"]
    assert iface.privateKeyFile == "/etc/wireguard/wg0.private"
    assert iface.ips == ["10.10.0.2/24"]
    assert iface.mtu == 1280
    assert iface.listenPort == 51821
    assert iface.fwMark == "0x1234"
    assert iface.table == "200"
    assert iface.metric == 700
    assert len(iface.peers) == 1
    assert iface.peers[0].presharedKeyFile == "/etc/wireguard/wg0-peer.psk"


@pytest.mark.nix_eval
def test_wireguard_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _enable_wg_quick(tmp_path, "wg0")
    _write_wg_conf(tmp_path, "wg0", WG0_CONF)

    mod = wireguard.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
