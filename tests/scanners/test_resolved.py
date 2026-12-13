from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.scanners.services.resolved import resolved
from nix_scribe.tools.eval import NixEvalResult

STOCK_RESOLVED_CONF = """\
#  This file is part of systemd.
#
# See resolved.conf(5) for details.

[Resolve]
#DNS=
#FallbackDNS=
#Domains=
#DNSSEC=no
#DNSOverTLS=no
#MulticastDNS=no
#LLMNR=no
#Cache=no-negative
#CacheFromLocalhost=no
#DNSStubListener=yes
#DNSStubListenerExtra=
#ReadEtcHosts=yes
#ResolveUnicastSingleLabel=no
#StaleRetentionSec=0
"""

CUSTOM_RESOLVED_CONF = """\
[Resolve]
DNS=1.1.1.1#cloudflare-dns.com 9.9.9.9#dns.quad9.net
FallbackDNS=8.8.8.8 2001:4860:4860::8888
Domains=~corp.example.com example.com
DNSSEC=allow-downgrade
DNSOverTLS=opportunistic
MulticastDNS=yes
LLMNR=resolve
Cache=no-negative
CacheFromLocalhost=no
DNSStubListener=yes
DNSStubListenerExtra=127.0.0.1:5353
ReadEtcHosts=yes
ResolveUnicastSingleLabel=no
StaleRetentionSec=1d
"""


def _enable_resolved_unit(
    root: Path,
    target_dir: str = "sysinit.target.wants",
) -> None:
    unit_dir = root / "usr" / "lib" / "systemd" / "system"
    unit_dir.mkdir(parents=True, exist_ok=True)
    (unit_dir / "systemd-resolved.service").write_text(
        "[Unit]\nDescription=Network Name Resolution\n",
        encoding="utf-8",
    )

    wants_dir = root / "etc" / "systemd" / "system" / target_dir
    wants_dir.mkdir(parents=True, exist_ok=True)
    (wants_dir / "systemd-resolved.service").symlink_to(
        "/usr/lib/systemd/system/systemd-resolved.service"
    )


def test_resolved_scanner_empty(tmp_path: Path) -> None:
    assert resolved.scan(SystemContext(tmp_path)) is None


def test_resolved_scanner_config_without_enabled_unit_returns_none(
    tmp_path: Path,
) -> None:
    systemd_dir = tmp_path / "etc" / "systemd"
    systemd_dir.mkdir(parents=True)
    (systemd_dir / "resolved.conf").write_text(CUSTOM_RESOLVED_CONF, encoding="utf-8")

    assert resolved.scan(SystemContext(tmp_path)) is None


def test_resolved_scanner_masked_unit_returns_none(tmp_path: Path) -> None:
    _enable_resolved_unit(tmp_path)
    (tmp_path / "etc" / "systemd" / "system" / "systemd-resolved.service").symlink_to(
        "/dev/null"
    )

    assert resolved.scan(SystemContext(tmp_path)) is None


def test_resolved_scanner_enabled_without_config(tmp_path: Path) -> None:
    _enable_resolved_unit(tmp_path)

    mod = resolved.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.settings_Resolve == {}
    assert mod.dnsDelegates == {}
    assert mod.resolve_claims() == set()

    cfg = emit_config(mod, source="services.resolved", prefix=mod.prefix)
    assert cfg.get(("services", "resolved", "enable")).value is True
    assert cfg.get(("services", "resolved", "settings", "Resolve")) is None
    assert cfg.get(("services", "resolved", "dnsDelegates")) is None


def test_resolved_scanner_enabled_via_dbus_alias(tmp_path: Path) -> None:
    unit_dir = tmp_path / "usr" / "lib" / "systemd" / "system"
    unit_dir.mkdir(parents=True)
    (unit_dir / "systemd-resolved.service").write_text(
        "[Unit]\nDescription=Network Name Resolution\n",
        encoding="utf-8",
    )
    etc_systemd = tmp_path / "etc" / "systemd" / "system"
    etc_systemd.mkdir(parents=True)
    (etc_systemd / "dbus-org.freedesktop.resolve1.service").symlink_to(
        "/usr/lib/systemd/system/systemd-resolved.service"
    )

    mod = resolved.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True


def test_resolved_scanner_stock_commented_config(tmp_path: Path) -> None:
    _enable_resolved_unit(tmp_path)
    systemd_dir = tmp_path / "etc" / "systemd"
    systemd_dir.mkdir(parents=True, exist_ok=True)
    (systemd_dir / "resolved.conf").write_text(STOCK_RESOLVED_CONF, encoding="utf-8")

    mod = resolved.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.settings_Resolve == {}


def test_resolved_scanner_custom_config(tmp_path: Path) -> None:
    _enable_resolved_unit(tmp_path)
    systemd_dir = tmp_path / "etc" / "systemd"
    systemd_dir.mkdir(parents=True, exist_ok=True)
    (systemd_dir / "resolved.conf").write_text(CUSTOM_RESOLVED_CONF, encoding="utf-8")

    mod = resolved.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.settings_Resolve == {
        "DNS": ["1.1.1.1#cloudflare-dns.com", "9.9.9.9#dns.quad9.net"],
        "FallbackDNS": ["8.8.8.8", "2001:4860:4860::8888"],
        "Domains": ["~corp.example.com", "example.com"],
        "DNSSEC": "allow-downgrade",
        "DNSOverTLS": "opportunistic",
        "MulticastDNS": True,
        "LLMNR": "resolve",
        "Cache": "no-negative",
        "CacheFromLocalhost": False,
        "DNSStubListener": True,
        "DNSStubListenerExtra": "127.0.0.1:5353",
        "ReadEtcHosts": True,
        "ResolveUnicastSingleLabel": False,
        "StaleRetentionSec": "1d",
    }
    assert mod.resolve_claims() == set()

    cfg = emit_config(mod, source="services.resolved", prefix=mod.prefix)
    assert cfg.get(("services", "resolved", "enable")).value is True
    assert cfg.get(("services", "resolved", "settings", "Resolve", "DNS")).value == [
        "1.1.1.1#cloudflare-dns.com",
        "9.9.9.9#dns.quad9.net",
    ]
    assert (
        cfg.get(("services", "resolved", "settings", "Resolve", "DNSOverTLS")).value
        == "opportunistic"
    )
    assert (
        cfg.get(("services", "resolved", "settings", "Resolve", "MulticastDNS")).value
        is True
    )


def test_resolved_scanner_dropin_precedence_and_suffix(tmp_path: Path) -> None:
    _enable_resolved_unit(tmp_path, target_dir="multi-user.target.wants")
    systemd_dir = tmp_path / "etc" / "systemd"
    dropin_dir = systemd_dir / "resolved.conf.d"
    dropin_dir.mkdir(parents=True, exist_ok=True)

    (systemd_dir / "resolved.conf").write_text(
        "[Resolve]\nDNS=1.1.1.1\nDNSSEC=yes\nFallbackDNS=8.8.8.8\n",
        encoding="utf-8",
    )
    (dropin_dir / "10-dns.conf").write_text(
        "[Resolve]\nDNS=9.9.9.9 149.112.112.112\nDNSOverTLS=yes\n",
        encoding="utf-8",
    )
    (dropin_dir / "20-override.conf").write_text(
        "[Resolve]\nDNSSEC=no\nFallbackDNS=\n",
        encoding="utf-8",
    )
    (dropin_dir / "99-ignored.bak").write_text(
        "[Resolve]\nDNS=4.2.2.1\n",
        encoding="utf-8",
    )

    mod = resolved.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.settings_Resolve == {
        "DNS": ["9.9.9.9", "149.112.112.112"],
        "DNSSEC": False,
        "DNSOverTLS": True,
        "FallbackDNS": "",
    }

    cfg = emit_config(mod, source="services.resolved", prefix=mod.prefix)
    fallback = cfg.get(("services", "resolved", "settings", "Resolve", "FallbackDNS"))
    assert fallback is not None
    assert fallback.value == ""


def test_resolved_scanner_malformed_ini_still_enables(tmp_path: Path) -> None:
    _enable_resolved_unit(tmp_path)
    systemd_dir = tmp_path / "etc" / "systemd"
    systemd_dir.mkdir(parents=True, exist_ok=True)
    (systemd_dir / "resolved.conf").write_text(
        "DNS=1.1.1.1\n",
        encoding="utf-8",
    )

    mod = resolved.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.settings_Resolve == {}


def test_resolved_scanner_dns_delegates(tmp_path: Path) -> None:
    _enable_resolved_unit(tmp_path)
    delegate_dir = tmp_path / "etc" / "systemd" / "dns-delegate.d"
    delegate_dir.mkdir(parents=True, exist_ok=True)

    (delegate_dir / "corp.dns-delegate").write_text(
        "[Delegate]\n"
        "DNS=10.0.0.53 10.0.0.54\n"
        "Domains=~corp.internal corp.internal\n"
        "DefaultRoute=no\n"
        "FirewallMark=42\n",
        encoding="utf-8",
    )
    (delegate_dir / "vpn.dns-delegate").write_text(
        "[Delegate]\nDNS=\nDomains=~vpn.example.com\nDefaultRoute=yes\n",
        encoding="utf-8",
    )

    mod = resolved.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.settings_Resolve == {}
    assert mod.dnsDelegates == {
        "corp": {
            "Delegate": {
                "DNS": ["10.0.0.53", "10.0.0.54"],
                "Domains": ["~corp.internal", "corp.internal"],
                "DefaultRoute": False,
                "FirewallMark": 42,
            }
        },
        "vpn": {
            "Delegate": {
                "DNS": "",
                "Domains": ["~vpn.example.com"],
                "DefaultRoute": True,
            }
        },
    }

    cfg = emit_config(mod, source="services.resolved", prefix=mod.prefix)
    assert cfg.get(
        ("services", "resolved", "dnsDelegates", "corp", "Delegate", "DNS")
    ).value == ["10.0.0.53", "10.0.0.54"]
    assert (
        cfg.get(
            ("services", "resolved", "dnsDelegates", "corp", "Delegate", "DefaultRoute")
        ).value
        is False
    )
    assert (
        cfg.get(
            (
                "services",
                "resolved",
                "dnsDelegates",
                "corp",
                "Delegate",
                "FirewallMark",
            )
        ).value
        == 42
    )
    vpn_dns = cfg.get(
        ("services", "resolved", "dnsDelegates", "vpn", "Delegate", "DNS")
    )
    assert vpn_dns is not None
    assert vpn_dns.value == ""


def test_resolved_scanner_dns_delegates_skips_invalid_entries(tmp_path: Path) -> None:
    _enable_resolved_unit(tmp_path)
    delegate_dir = tmp_path / "etc" / "systemd" / "dns-delegate.d"
    delegate_dir.mkdir(parents=True, exist_ok=True)
    dev_dir = tmp_path / "dev"
    dev_dir.mkdir(parents=True, exist_ok=True)
    (dev_dir / "null").write_text("", encoding="utf-8")

    (delegate_dir / "valid.dns-delegate").write_text(
        "[Delegate]\nDNS=203.0.113.47\nDomains=foobar.com\n",
        encoding="utf-8",
    )
    (delegate_dir / "ignored.conf").write_text(
        "[Delegate]\nDNS=1.1.1.1\n",
        encoding="utf-8",
    )
    (delegate_dir / ".dns-delegate").write_text(
        "[Delegate]\nDNS=1.1.1.1\n",
        encoding="utf-8",
    )
    (delegate_dir / "subdir.dns-delegate").mkdir()
    (delegate_dir / "masked.dns-delegate").symlink_to("/dev/null")
    (delegate_dir / "dangling.dns-delegate").symlink_to("/nonexistent.dns-delegate")
    (delegate_dir / "malformed.dns-delegate").write_text(
        "DNS=1.1.1.1\n",
        encoding="utf-8",
    )
    (delegate_dir / "empty.dns-delegate").write_text(
        "[Delegate]\n#DNS=\n",
        encoding="utf-8",
    )

    mod = resolved.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.dnsDelegates == {
        "valid": {
            "Delegate": {
                "DNS": ["203.0.113.47"],
                "Domains": ["foobar.com"],
            }
        }
    }


@pytest.mark.nix_eval
def test_resolved_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _enable_resolved_unit(tmp_path)
    systemd_dir = tmp_path / "etc" / "systemd"
    dropin_dir = systemd_dir / "resolved.conf.d"
    dropin_dir.mkdir(parents=True, exist_ok=True)
    delegate_dir = systemd_dir / "dns-delegate.d"
    delegate_dir.mkdir(parents=True, exist_ok=True)

    (systemd_dir / "resolved.conf").write_text(CUSTOM_RESOLVED_CONF, encoding="utf-8")
    (dropin_dir / "10-override.conf").write_text(
        "[Resolve]\nDNSOverTLS=yes\nFallbackDNS=\n",
        encoding="utf-8",
    )
    (delegate_dir / "corp.dns-delegate").write_text(
        "[Delegate]\n"
        "DNS=10.0.0.53 10.0.0.54\n"
        "Domains=~corp.internal\n"
        "DefaultRoute=no\n"
        "FirewallMark=42\n",
        encoding="utf-8",
    )
    (delegate_dir / "reset.dns-delegate").write_text(
        "[Delegate]\nDNS=\nDomains=~reset.internal\n",
        encoding="utf-8",
    )

    mod = resolved.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.settings_Resolve["FallbackDNS"] == ""
    assert "corp" in mod.dnsDelegates
    assert mod.dnsDelegates["reset"]["Delegate"]["DNS"] == ""
    assert assert_nix_evaluates(mod).ok
