from collections.abc import Callable
from pathlib import Path

import pytest
from nix_scribe_tools.eval import NixEvalResult

from nix_scribe.export.defaults import DefaultsMode, filter_defaults
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.scanners.services.printing import printing

DEFAULT_DISTRO_CUPSD_CONF = """\
# Configuration file for the CUPS scheduler.
LogLevel warn
MaxLogSize 0
Listen localhost:631
Listen /run/cups/cups.sock
Browsing Yes
BrowseLocalProtocols dnssd
DefaultAuthType Basic
WebInterface Yes

<Location />
  Order allow,deny
</Location>

<Location /admin>
  AuthType Default
  Require user @SYSTEM
  Order allow,deny
</Location>
"""

CUSTOM_CUPSD_CONF = """\
LogLevel debug
Port 631
Listen 192.168.1.10:631
Listen /run/cups/cups.sock
DefaultShared Yes
Browsing Yes
WebInterface No

<Location />
  Order allow,deny
  Allow @LOCAL
  Allow from 10.0.0.0/8
</Location>

<Location /admin>
  Order allow,deny
  Allow 192.168.1.5
</Location>
"""

CUSTOM_CUPS_FILES_CONF = """\
# CUPS files configuration
TempDir /var/spool/cups/tmp
"""

DEFAULT_SNMP_CONF = """\
# Default SNMP configuration
Address @LOCAL
Community public
"""

CUSTOM_SNMP_CONF = """\
Address 192.168.1.50
Community private
"""

CLIENT_CONF = """\
# Remote CUPS server
ServerName print.example.com
Encryption Required
"""

BROWSED_CONF = """\
# Remote printer discovery
BrowseRemoteProtocols dnssd
BrowsePoll cups.example.com
"""


def _create_service_unit(tmp_path: Path, unit: str) -> None:
    unit_dir = tmp_path / "usr" / "lib" / "systemd" / "system"
    unit_dir.mkdir(parents=True, exist_ok=True)
    (unit_dir / unit).write_text("[Unit]\nDescription=CUPS\n", encoding="utf-8")


def _enable_service(tmp_path: Path, unit: str) -> None:
    _create_service_unit(tmp_path, unit)

    wants_dir = tmp_path / "etc" / "systemd" / "system" / "multi-user.target.wants"
    wants_dir.mkdir(parents=True, exist_ok=True)
    (wants_dir / unit).symlink_to(f"/usr/lib/systemd/system/{unit}")


def _enable_socket(tmp_path: Path, unit: str) -> None:
    unit_dir = tmp_path / "usr" / "lib" / "systemd" / "system"
    unit_dir.mkdir(parents=True, exist_ok=True)
    (unit_dir / unit).write_text("[Socket]\nListenStream=631\n", encoding="utf-8")

    wants_dir = tmp_path / "etc" / "systemd" / "system" / "sockets.target.wants"
    wants_dir.mkdir(parents=True, exist_ok=True)
    (wants_dir / unit).symlink_to(f"/usr/lib/systemd/system/{unit}")


def test_printing_scanner_empty(tmp_path: Path) -> None:
    assert printing.scan(SystemContext(tmp_path)) is None


def test_printing_scanner_config_without_enabled_unit(tmp_path: Path) -> None:
    cups_dir = tmp_path / "etc" / "cups"
    cups_dir.mkdir(parents=True)
    (cups_dir / "cupsd.conf").write_text(DEFAULT_DISTRO_CUPSD_CONF, encoding="utf-8")

    assert printing.scan(SystemContext(tmp_path)) is None


def test_printing_scanner_masked_socket(tmp_path: Path) -> None:
    _create_service_unit(tmp_path, "cups.service")
    _enable_socket(tmp_path, "cups.socket")
    mask_path = tmp_path / "etc" / "systemd" / "system" / "cups.socket"
    mask_path.symlink_to("/dev/null")

    assert printing.scan(SystemContext(tmp_path)) is None


def test_printing_scanner_masked_service_with_enabled_socket(tmp_path: Path) -> None:
    _create_service_unit(tmp_path, "cups.service")
    _enable_socket(tmp_path, "cups.socket")
    mask_path = tmp_path / "etc" / "systemd" / "system" / "cups.service"
    mask_path.symlink_to("/dev/null")

    assert printing.scan(SystemContext(tmp_path)) is None


def test_printing_scanner_socket_activated_distro_defaults(tmp_path: Path) -> None:
    _create_service_unit(tmp_path, "cups.service")
    _enable_socket(tmp_path, "cups.socket")
    cups_dir = tmp_path / "etc" / "cups"
    cups_dir.mkdir(parents=True)
    (cups_dir / "cupsd.conf").write_text(DEFAULT_DISTRO_CUPSD_CONF, encoding="utf-8")
    (cups_dir / "snmp.conf").write_text(DEFAULT_SNMP_CONF, encoding="utf-8")

    mod = printing.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.startWhenNeeded is None
    assert mod.listenAddresses == ["localhost:631"]
    assert mod.allowFrom == []
    assert mod.defaultShared is None
    assert mod.browsing is True
    assert mod.webInterface is True
    assert mod.logLevel == "warn"
    assert mod.snmpConf is None
    assert mod.browsed_enable is None
    assert mod.resolve_claims() == {"cups"}

    filtered, _ = filter_defaults(
        emit_config(mod, source="services.printing", prefix=mod.prefix),
        mode=DefaultsMode.KEEP_ENABLE,
    )
    assert filtered.get(("services", "printing", "listenAddresses")) is None
    assert filtered.get(("services", "printing", "webInterface")) is None
    assert filtered.get(("services", "printing", "browsing")).value is True
    assert filtered.get(("services", "printing", "logLevel")).value == "warn"


def test_printing_scanner_service_custom_config(tmp_path: Path) -> None:
    _enable_service(tmp_path, "cups.service")
    cups_dir = tmp_path / "etc" / "cups"
    cups_dir.mkdir(parents=True)
    (cups_dir / "cupsd.conf").write_text(CUSTOM_CUPSD_CONF, encoding="utf-8")
    (cups_dir / "cups-files.conf").write_text(CUSTOM_CUPS_FILES_CONF, encoding="utf-8")
    (cups_dir / "client.conf").write_text(CLIENT_CONF, encoding="utf-8")
    (cups_dir / "snmp.conf").write_text(CUSTOM_SNMP_CONF, encoding="utf-8")

    mod = printing.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.startWhenNeeded is False
    assert mod.listenAddresses == ["*:631", "192.168.1.10:631"]
    assert mod.allowFrom == ["@LOCAL", "10.0.0.0/8"]
    assert mod.defaultShared is True
    assert mod.browsing is True
    assert mod.webInterface is False
    assert mod.logLevel == "debug"
    assert mod.tempDir == "/var/spool/cups/tmp"
    assert mod.clientConf == "ServerName print.example.com\nEncryption Required"
    assert mod.snmpConf == "Address 192.168.1.50\nCommunity private"
    assert mod.resolve_claims() == {"cups"}

    cfg = emit_config(mod, source="services.printing", prefix=mod.prefix)
    assert cfg.get(("services", "printing", "enable")).value is True
    assert cfg.get(("services", "printing", "startWhenNeeded")).value is False
    assert cfg.get(("services", "printing", "listenAddresses")).value == [
        "*:631",
        "192.168.1.10:631",
    ]
    assert cfg.get(("services", "printing", "allowFrom")).value == [
        "@LOCAL",
        "10.0.0.0/8",
    ]
    assert cfg.get(("services", "printing", "defaultShared")).value is True
    assert cfg.get(("services", "printing", "browsing")).value is True
    assert cfg.get(("services", "printing", "webInterface")).value is False
    assert cfg.get(("services", "printing", "logLevel")).value == "debug"
    assert cfg.get(("services", "printing", "tempDir")).value == "/var/spool/cups/tmp"


def test_printing_scanner_legacy_arch_unit_and_browsed(tmp_path: Path) -> None:
    _enable_service(tmp_path, "org.cups.cupsd.service")
    _enable_service(tmp_path, "cups-browsed.service")
    cups_dir = tmp_path / "etc" / "cups"
    cups_dir.mkdir(parents=True)
    (cups_dir / "cups-browsed.conf").write_text(BROWSED_CONF, encoding="utf-8")

    mod = printing.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.startWhenNeeded is False
    assert mod.browsed_enable is True
    assert mod.browsedConf == "BrowseRemoteProtocols dnssd\nBrowsePoll cups.example.com"
    assert mod.resolve_claims() == {"cups", "cups-browsed"}

    cfg = emit_config(mod, source="services.printing", prefix=mod.prefix)
    assert cfg.get(("services", "printing", "browsed", "enable")).value is True
    assert (
        cfg.get(("services", "printing", "browsedConf")).value
        == "BrowseRemoteProtocols dnssd\nBrowsePoll cups.example.com"
    )


@pytest.mark.nix_eval
def test_printing_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _enable_service(tmp_path, "cups.service")
    _enable_service(tmp_path, "cups-browsed.service")
    cups_dir = tmp_path / "etc" / "cups"
    cups_dir.mkdir(parents=True)
    (cups_dir / "cupsd.conf").write_text(CUSTOM_CUPSD_CONF, encoding="utf-8")
    (cups_dir / "cups-files.conf").write_text(CUSTOM_CUPS_FILES_CONF, encoding="utf-8")
    (cups_dir / "client.conf").write_text(CLIENT_CONF, encoding="utf-8")
    (cups_dir / "cups-browsed.conf").write_text(BROWSED_CONF, encoding="utf-8")
    (cups_dir / "snmp.conf").write_text(CUSTOM_SNMP_CONF, encoding="utf-8")

    mod = printing.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
