from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.asset import Asset
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.modules.nixos.networking.firewall import PortClaim
from nix_scribe.scanners.services.avahi import avahi
from nix_scribe.tools.eval import NixEvalResult

REALISTIC_AVAHI_CONF = """\
# See avahi-daemon.conf(5) for more information
[server]
host-name=workstation
domain-name=local
browse-domains=0pointer.de, zeroconf.org
use-ipv4=yes
use-ipv6=no
allow-interfaces=eth0, wlan0
deny-interfaces=docker0
allow-point-to-point=no
cache-entries-max=2048
enable-dbus=warn
ratelimit-interval-usec=1000000
ratelimit-burst=1000

[wide-area]
enable-wide-area=yes

[publish]
disable-publishing=no
disable-user-service-publishing=no
publish-addresses=yes
publish-hinfo=no
publish-workstation=no
publish-domain=yes
publish-dns-servers=192.168.50.1, 192.168.50.2

[reflector]
enable-reflector=yes
reflect-ipv=no
reflect-filters=_airplay._tcp.local,_raop._tcp.local

[rlimits]
rlimit-as=
rlimit-core=0
rlimit-nofile=768
"""

SSH_SERVICE_XML = """\
<?xml version="1.0" standalone='no'?><!--*-nxml-*-->
<!DOCTYPE service-group SYSTEM "avahi-service.dtd">
<service-group>
  <name replace-wildcards="yes">%h</name>
  <service>
    <type>_ssh._tcp</type>
    <port>22</port>
  </service>
</service-group>
"""


def _enable_avahi_service(root: Path) -> None:
    unit_dir = root / "usr" / "lib" / "systemd" / "system"
    unit_dir.mkdir(parents=True, exist_ok=True)
    (unit_dir / "avahi-daemon.service").write_text("[Unit]\nDescription=Avahi\n")

    wants_dir = root / "etc" / "systemd" / "system" / "multi-user.target.wants"
    wants_dir.mkdir(parents=True, exist_ok=True)
    (wants_dir / "avahi-daemon.service").symlink_to(
        "/usr/lib/systemd/system/avahi-daemon.service"
    )


def _enable_avahi_socket(root: Path) -> None:
    unit_dir = root / "usr" / "lib" / "systemd" / "system"
    unit_dir.mkdir(parents=True, exist_ok=True)
    (unit_dir / "avahi-daemon.service").write_text("[Unit]\nDescription=Avahi\n")
    (unit_dir / "avahi-daemon.socket").write_text("[Socket]\n")

    wants_dir = root / "etc" / "systemd" / "system" / "sockets.target.wants"
    wants_dir.mkdir(parents=True, exist_ok=True)
    (wants_dir / "avahi-daemon.socket").symlink_to(
        "/usr/lib/systemd/system/avahi-daemon.socket"
    )


def test_avahi_scanner_empty(tmp_path: Path) -> None:
    assert avahi.scan(SystemContext(tmp_path)) is None


def test_avahi_scanner_disabled_with_config_returns_none(tmp_path: Path) -> None:
    conf_dir = tmp_path / "etc" / "avahi"
    conf_dir.mkdir(parents=True)
    (conf_dir / "avahi-daemon.conf").write_text(REALISTIC_AVAHI_CONF, encoding="utf-8")

    unit_dir = tmp_path / "usr" / "lib" / "systemd" / "system"
    unit_dir.mkdir(parents=True)
    (unit_dir / "avahi-daemon.service").write_text("[Unit]\n")

    assert avahi.scan(SystemContext(tmp_path)) is None


def test_avahi_scanner_enabled_via_dbus_alias(tmp_path: Path) -> None:
    unit_dir = tmp_path / "usr" / "lib" / "systemd" / "system"
    unit_dir.mkdir(parents=True)
    (unit_dir / "avahi-daemon.service").write_text("[Unit]\n")

    etc_systemd = tmp_path / "etc" / "systemd" / "system"
    etc_systemd.mkdir(parents=True)
    (etc_systemd / "dbus-org.freedesktop.Avahi.service").symlink_to(
        "/usr/lib/systemd/system/avahi-daemon.service"
    )

    mod = avahi.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.resolve_claims() == {"avahi", PortClaim("udp", 5353)}


def test_avahi_scanner_enabled_via_socket(tmp_path: Path) -> None:
    _enable_avahi_socket(tmp_path)

    mod = avahi.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True


def test_avahi_scanner_masked_socket_returns_none(tmp_path: Path) -> None:
    _enable_avahi_socket(tmp_path)
    (tmp_path / "etc" / "systemd" / "system" / "avahi-daemon.socket").symlink_to(
        "/dev/null"
    )

    assert avahi.scan(SystemContext(tmp_path)) is None


def test_avahi_scanner_socket_wants_masked_to_dev_null_returns_none(
    tmp_path: Path,
) -> None:
    unit_dir = tmp_path / "usr" / "lib" / "systemd" / "system"
    unit_dir.mkdir(parents=True)
    (unit_dir / "avahi-daemon.service").write_text("[Unit]\nDescription=Avahi\n")
    (unit_dir / "avahi-daemon.socket").write_text("[Socket]\n")

    dev_dir = tmp_path / "dev"
    dev_dir.mkdir()
    (dev_dir / "null").write_text("")

    wants_dir = tmp_path / "etc" / "systemd" / "system" / "sockets.target.wants"
    wants_dir.mkdir(parents=True)
    (wants_dir / "avahi-daemon.socket").symlink_to("/dev/null")

    assert avahi.scan(SystemContext(tmp_path)) is None


def test_avahi_scanner_masked_service_with_enabled_socket_returns_none(
    tmp_path: Path,
) -> None:
    _enable_avahi_socket(tmp_path)
    (tmp_path / "etc" / "systemd" / "system" / "avahi-daemon.service").symlink_to(
        "/dev/null"
    )

    assert avahi.scan(SystemContext(tmp_path)) is None


def test_avahi_scanner_full_config_and_services(tmp_path: Path) -> None:
    _enable_avahi_service(tmp_path)

    avahi_dir = tmp_path / "etc" / "avahi"
    services_dir = avahi_dir / "services"
    services_dir.mkdir(parents=True)
    (avahi_dir / "avahi-daemon.conf").write_text(REALISTIC_AVAHI_CONF, encoding="utf-8")
    (services_dir / "ssh.service").write_text(SSH_SERVICE_XML, encoding="utf-8")
    (services_dir / "ignored.txt").write_text("not a service", encoding="utf-8")
    (services_dir / "subdir.service").mkdir()

    (tmp_path / "etc" / "nsswitch.conf").write_text(
        "hosts: files mdns4_minimal [NOTFOUND=return] dns\n",
        encoding="utf-8",
    )

    mod = avahi.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.wideArea is True
    assert mod.nssmdns4 is True
    assert mod.nssmdns6 is None
    assert mod.nssmdnsFull is None
    assert mod.resolve_claims() == {"avahi", "nssmdns", PortClaim("udp", 5353)}

    assert mod.settings == {
        "server": {
            "host-name": "workstation",
            "domain-name": "local",
            "browse-domains": ["0pointer.de", "zeroconf.org"],
            "use-ipv4": True,
            "use-ipv6": False,
            "allow-interfaces": ["eth0", "wlan0"],
            "deny-interfaces": ["docker0"],
            "allow-point-to-point": False,
            "cache-entries-max": 2048,
            "enable-dbus": "warn",
            "ratelimit-interval-usec": 1000000,
            "ratelimit-burst": 1000,
        },
        "publish": {
            "disable-publishing": False,
            "disable-user-service-publishing": False,
            "publish-addresses": True,
            "publish-hinfo": False,
            "publish-workstation": False,
            "publish-domain": True,
            "publish-dns-servers": ["192.168.50.1", "192.168.50.2"],
        },
        "reflector": {
            "enable-reflector": True,
            "reflect-ipv": False,
            "reflect-filters": ["_airplay._tcp.local", "_raop._tcp.local"],
        },
        "rlimits": {
            "rlimit-core": 0,
            "rlimit-nofile": 768,
        },
    }

    assert mod.extraServiceFiles == {
        "ssh": Asset("avahi-ssh.service", SSH_SERVICE_XML),
    }

    cfg = emit_config(mod, source="services.avahi", prefix=mod.prefix)
    assert cfg.get(("services", "avahi", "enable")).value is True
    assert cfg.get(("services", "avahi", "wideArea")).value is True
    assert cfg.get(("services", "avahi", "nssmdns4")).value is True
    assert (
        cfg.get(("services", "avahi", "settings", "server", "use-ipv4")).value is True
    )
    assert cfg.get(("services", "avahi", "extraServiceFiles", "ssh")).value == Asset(
        "avahi-ssh.service", SSH_SERVICE_XML
    )


@pytest.mark.parametrize(
    ("hosts_line", "expected_4", "expected_6", "expected_full"),
    [
        ("hosts: files dns\n", None, None, None),
        ("hosts: files mdns4_minimal [NOTFOUND=return] dns\n", True, None, None),
        ("hosts: files mdns6_minimal [NOTFOUND=return] dns\n", None, True, None),
        ("hosts: files mdns_minimal [NOTFOUND=return] dns\n", True, True, None),
        ("hosts: files mdns4_minimal [NOTFOUND=return] dns mdns4\n", True, None, True),
        ("hosts: files mdns6_minimal [NOTFOUND=return] dns mdns6\n", None, True, True),
        ("hosts: files mdns_minimal [NOTFOUND=return] dns mdns\n", True, True, True),
    ],
)
def test_avahi_scanner_nssmdns_variants(
    tmp_path: Path,
    hosts_line: str,
    expected_4: bool | None,
    expected_6: bool | None,
    expected_full: bool | None,
) -> None:
    _enable_avahi_service(tmp_path)
    (tmp_path / "etc" / "nsswitch.conf").write_text(hosts_line, encoding="utf-8")

    mod = avahi.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.nssmdns4 is expected_4
    assert mod.nssmdns6 is expected_6
    assert mod.nssmdnsFull is expected_full

    expected_claims = (
        {"avahi", "nssmdns", PortClaim("udp", 5353)}
        if (expected_4 or expected_6)
        else {"avahi", PortClaim("udp", 5353)}
    )
    assert mod.resolve_claims() == expected_claims


def test_avahi_scanner_invalid_values_and_wide_area_disabled(tmp_path: Path) -> None:
    _enable_avahi_service(tmp_path)
    avahi_dir = tmp_path / "etc" / "avahi"
    avahi_dir.mkdir(parents=True)
    (avahi_dir / "avahi-daemon.conf").write_text(
        """\
[server]
use-ipv4=notabool
cache-entries-max=invalid_int
allow-interfaces= , ,
domain-name=lan

[wide-area]
enable-wide-area=no
""",
        encoding="utf-8",
    )

    mod = avahi.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.wideArea is None
    assert mod.settings == {"server": {"domain-name": "lan"}}


def test_avahi_scanner_malformed_ini_still_enables(tmp_path: Path) -> None:
    _enable_avahi_service(tmp_path)
    avahi_dir = tmp_path / "etc" / "avahi"
    avahi_dir.mkdir(parents=True)
    (avahi_dir / "avahi-daemon.conf").write_text(
        "not a valid ini header\nkey=val\n", encoding="utf-8"
    )

    mod = avahi.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.settings == {}


@pytest.mark.nix_eval
def test_avahi_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _enable_avahi_service(tmp_path)

    avahi_dir = tmp_path / "etc" / "avahi"
    services_dir = avahi_dir / "services"
    services_dir.mkdir(parents=True)
    (avahi_dir / "avahi-daemon.conf").write_text(REALISTIC_AVAHI_CONF, encoding="utf-8")
    (services_dir / "ssh.service").write_text(SSH_SERVICE_XML, encoding="utf-8")
    (tmp_path / "etc" / "nsswitch.conf").write_text(
        "hosts: files mdns4_minimal [NOTFOUND=return] dns mdns4\n",
        encoding="utf-8",
    )

    mod = avahi.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
