from collections.abc import Callable
from pathlib import Path

import pytest
from nix_scribe_tools.eval import NixEvalResult

from nix_scribe.export.defaults import DefaultsMode, filter_defaults
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.scanners.services.tailscale import tailscale

DEFAULT_ARCH_TAILSCALED = """\
# Set the port to listen on for incoming VPN packets.
PORT="41641"

# Extra flags you might want to pass to tailscaled.
FLAGS=""
"""

CUSTOM_DEBIAN_TAILSCALED = """\
PORT="41642"
FLAGS="--tun=userspace-networking --socks5-server=localhost:1055 --outbound-http-proxy-listen=localhost:1055"
TS_PERMIT_CERT_UID="caddy"
TS_DISABLE_TAILDROP="true"
TS_NO_LOGS_NO_SUPPORT="true"
"""

FEDORA_SYSCONFIG_TAILSCALED = """\
PORT="0"
FLAGS="-tun custom0 -no-logs-no-support --verbose=1"
TS_PERMIT_CERT_UID=1000
"""


def _enable_tailscaled(tmp_path: Path) -> None:
    unit_dir = tmp_path / "usr" / "lib" / "systemd" / "system"
    unit_dir.mkdir(parents=True, exist_ok=True)
    (unit_dir / "tailscaled.service").write_text(
        "[Unit]\nDescription=Tailscale node agent\n", encoding="utf-8"
    )

    wants_dir = tmp_path / "etc" / "systemd" / "system" / "multi-user.target.wants"
    wants_dir.mkdir(parents=True, exist_ok=True)
    (wants_dir / "tailscaled.service").symlink_to(
        "/usr/lib/systemd/system/tailscaled.service"
    )


def test_tailscale_scanner_empty(tmp_path: Path) -> None:
    assert tailscale.scan(SystemContext(tmp_path)) is None


def test_tailscale_scanner_disabled_with_config(tmp_path: Path) -> None:
    unit_dir = tmp_path / "usr" / "lib" / "systemd" / "system"
    unit_dir.mkdir(parents=True)
    (unit_dir / "tailscaled.service").write_text("[Unit]\n", encoding="utf-8")

    default_dir = tmp_path / "etc" / "default"
    default_dir.mkdir(parents=True)
    (default_dir / "tailscaled").write_text(DEFAULT_ARCH_TAILSCALED, encoding="utf-8")

    assert tailscale.scan(SystemContext(tmp_path)) is None


def test_tailscale_scanner_masked_service(tmp_path: Path) -> None:
    _enable_tailscaled(tmp_path)
    etc_systemd = tmp_path / "etc" / "systemd" / "system"
    (etc_systemd / "tailscaled.service").symlink_to("/dev/null")

    assert tailscale.scan(SystemContext(tmp_path)) is None


def test_tailscale_scanner_enabled_without_env_file(tmp_path: Path) -> None:
    _enable_tailscaled(tmp_path)

    mod = tailscale.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.port is None
    assert mod.interfaceName is None
    assert mod.permitCertUid is None
    assert mod.disableTaildrop is None
    assert mod.disableUpstreamLogging is None
    assert mod.extraDaemonFlags == []
    assert mod.resolve_claims() == {"tailscale"}


def test_tailscale_scanner_default_arch_config_omits_defaults(tmp_path: Path) -> None:
    _enable_tailscaled(tmp_path)
    default_dir = tmp_path / "etc" / "default"
    default_dir.mkdir(parents=True)
    (default_dir / "tailscaled").write_text(DEFAULT_ARCH_TAILSCALED, encoding="utf-8")

    mod = tailscale.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.port == 41641
    assert mod.interfaceName is None
    assert mod.extraDaemonFlags == []

    cfg = emit_config(mod, source="services.tailscale", prefix=mod.prefix)
    filtered, _ = filter_defaults(cfg, mode=DefaultsMode.KEEP_ENABLE)
    assert filtered.get(("services", "tailscale", "enable")).value is True
    assert filtered.get(("services", "tailscale", "port")) is None
    assert filtered.get(("services", "tailscale", "interfaceName")) is None


def test_tailscale_scanner_custom_debian_config(tmp_path: Path) -> None:
    _enable_tailscaled(tmp_path)
    default_dir = tmp_path / "etc" / "default"
    default_dir.mkdir(parents=True)
    (default_dir / "tailscaled").write_text(CUSTOM_DEBIAN_TAILSCALED, encoding="utf-8")

    mod = tailscale.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.port == 41642
    assert mod.interfaceName == "userspace-networking"
    assert mod.permitCertUid == "caddy"
    assert mod.disableTaildrop is True
    assert mod.disableUpstreamLogging is True
    assert mod.extraDaemonFlags == [
        "--socks5-server=localhost:1055",
        "--outbound-http-proxy-listen=localhost:1055",
    ]
    assert mod.resolve_claims() == {"tailscale"}

    cfg = emit_config(mod, source="services.tailscale", prefix=mod.prefix)
    assert cfg.get(("services", "tailscale", "enable")).value is True
    assert cfg.get(("services", "tailscale", "port")).value == 41642
    assert (
        cfg.get(("services", "tailscale", "interfaceName")).value
        == "userspace-networking"
    )
    assert cfg.get(("services", "tailscale", "permitCertUid")).value == "caddy"
    assert cfg.get(("services", "tailscale", "disableTaildrop")).value is True
    assert cfg.get(("services", "tailscale", "disableUpstreamLogging")).value is True
    assert cfg.get(("services", "tailscale", "extraDaemonFlags")).value == [
        "--socks5-server=localhost:1055",
        "--outbound-http-proxy-listen=localhost:1055",
    ]


def test_tailscale_scanner_fedora_sysconfig(tmp_path: Path) -> None:
    _enable_tailscaled(tmp_path)
    sysconfig_dir = tmp_path / "etc" / "sysconfig"
    sysconfig_dir.mkdir(parents=True)
    (sysconfig_dir / "tailscaled").write_text(
        FEDORA_SYSCONFIG_TAILSCALED, encoding="utf-8"
    )

    mod = tailscale.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.port == 0
    assert mod.interfaceName == "custom0"
    assert mod.permitCertUid == "1000"
    assert mod.disableUpstreamLogging is True
    assert mod.disableTaildrop is None
    assert mod.extraDaemonFlags == ["--verbose=1"]


def test_tailscale_scanner_flags_override_port_and_default_tun(tmp_path: Path) -> None:
    _enable_tailscaled(tmp_path)
    default_dir = tmp_path / "etc" / "default"
    default_dir.mkdir(parents=True)
    (default_dir / "tailscaled").write_text(
        'PORT="41641"\nFLAGS="--port 45000 --tun tailscale0 --no-logs-no-support=false"\n',
        encoding="utf-8",
    )

    mod = tailscale.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.port == 45000
    assert mod.interfaceName == "tailscale0"
    assert mod.disableUpstreamLogging is None
    assert mod.extraDaemonFlags == []
    filtered, _ = filter_defaults(
        emit_config(mod, source="services.tailscale", prefix=mod.prefix),
        mode=DefaultsMode.KEEP_ENABLE,
    )
    assert filtered.get(("services", "tailscale", "interfaceName")) is None


def test_tailscale_scanner_edge_cases(tmp_path: Path) -> None:
    _enable_tailscaled(tmp_path)
    default_dir = tmp_path / "etc" / "default"
    default_dir.mkdir(parents=True)
    (default_dir / "tailscaled").write_text(
        'PORT="99999"\nTS_PERMIT_CERT_UID="   "\nTS_DISABLE_TAILDROP="false"\nFLAGS="--port invalid --tun"\n',
        encoding="utf-8",
    )

    mod = tailscale.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.port is None
    assert mod.interfaceName is None
    assert mod.permitCertUid is None
    assert mod.disableTaildrop is None
    assert mod.extraDaemonFlags == []


def test_tailscale_scanner_malformed_flags_quotes(tmp_path: Path) -> None:
    _enable_tailscaled(tmp_path)
    default_dir = tmp_path / "etc" / "default"
    default_dir.mkdir(parents=True)
    (default_dir / "tailscaled").write_text(
        'PORT="41643"\nFLAGS="--tun \'unclosed"\n',
        encoding="utf-8",
    )

    mod = tailscale.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.port == 41643
    assert mod.interfaceName is None
    assert mod.extraDaemonFlags == []


@pytest.mark.nix_eval
def test_tailscale_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _enable_tailscaled(tmp_path)
    default_dir = tmp_path / "etc" / "default"
    default_dir.mkdir(parents=True)
    (default_dir / "tailscaled").write_text(CUSTOM_DEBIAN_TAILSCALED, encoding="utf-8")

    mod = tailscale.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
