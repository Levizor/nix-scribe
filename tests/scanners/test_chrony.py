from collections.abc import Callable
from pathlib import Path

import pytest
from nix_scribe_tools.eval import NixEvalResult

from nix_scribe.export.defaults import DefaultsMode, filter_defaults
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.services.chrony import chrony

FEDORA_CHRONY_CONF = """\
pool 2.fedora.pool.ntp.org iburst
sourcedir /run/chrony-dhcp
driftfile /var/lib/chrony/drift
makestep 1.0 3
rtcsync
ntsdumpdir /var/lib/chrony
leapseclist /usr/share/zoneinfo/leap-seconds.list
logdir /var/log/chrony
"""

FEDORA_SYSCONFIG = """\
# Command-line options for chronyd
OPTIONS="-F 2"
"""

UBUNTU_CHRONY_CONF = """\
confdir /etc/chrony/conf.d
pool ntp.ubuntu.com iburst maxsources 4
sourcedir /run/chrony-dhcp
sourcedir /etc/chrony/sources.d
keyfile /etc/chrony/chrony.keys
driftfile /var/lib/chrony/chrony.drift
ntsdumpdir /var/lib/chrony
logdir /var/log/chrony
maxupdateskew 100.0
rtcsync
makestep 1 3
leapsectz right/UTC
"""

UBUNTU_DEFAULT_CHRONY = """\
DAEMON_OPTS="-F 1"
SYNC_IN_CONTAINER="no"
"""

ARCH_CHRONY_CONF = """\
! server 0.arch.pool.ntp.org iburst
! server 1.arch.pool.ntp.org iburst
pool 2.arch.pool.ntp.org iburst
! maxupdateskew 100
driftfile /var/lib/chrony/drift
rtconutc
"""


def _enable_unit(tmp_path: Path, unit_name: str) -> None:
    systemd_dir = tmp_path / "usr/lib/systemd/system"
    systemd_dir.mkdir(parents=True, exist_ok=True)
    (systemd_dir / unit_name).write_text(
        "[Unit]\nDescription=chrony\n", encoding="utf-8"
    )

    wants_dir = tmp_path / "etc/systemd/system/multi-user.target.wants"
    wants_dir.mkdir(parents=True, exist_ok=True)
    (wants_dir / unit_name).symlink_to(f"/usr/lib/systemd/system/{unit_name}")


def test_chrony_scanner_is_discovered() -> None:
    scanners = ScannerLoader().discover()
    assert "services.chrony" in scanners


def test_chrony_scanner_empty(tmp_path: Path) -> None:
    assert chrony.scan(SystemContext(tmp_path)) is None


def test_chrony_scanner_config_without_enabled_service_returns_none(
    tmp_path: Path,
) -> None:
    etc = tmp_path / "etc"
    etc.mkdir(parents=True)
    (etc / "chrony.conf").write_text(FEDORA_CHRONY_CONF, encoding="utf-8")

    assert chrony.scan(SystemContext(tmp_path)) is None


def test_chrony_scanner_fedora_layout(tmp_path: Path) -> None:
    _enable_unit(tmp_path, "chronyd.service")
    (tmp_path / "etc").mkdir(parents=True, exist_ok=True)
    (tmp_path / "etc/chrony.conf").write_text(FEDORA_CHRONY_CONF, encoding="utf-8")
    sysconfig = tmp_path / "etc/sysconfig"
    sysconfig.mkdir(parents=True)
    (sysconfig / "chronyd").write_text(FEDORA_SYSCONFIG, encoding="utf-8")

    mod = chrony.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.enableRTCTrimming is False
    assert mod.directory == "/var/lib/chrony"
    assert mod.extraFlags == []
    assert mod.resolve_claims() == {"chrony"}
    assert mod.extraConfig is not None
    assert "pool 2.fedora.pool.ntp.org iburst" not in mod.extraConfig
    assert "makestep 1.0 3" in mod.extraConfig
    assert "rtcsync" in mod.extraConfig
    assert "driftfile" not in mod.extraConfig
    assert "sourcedir" not in mod.extraConfig
    assert "ntsdumpdir" not in mod.extraConfig

    cfg = emit_config(mod, source="services.chrony", prefix=mod.prefix)
    filtered, _ = filter_defaults(cfg, mode=DefaultsMode.KEEP_ENABLE)
    assert filtered.get(("services", "chrony", "enable")).value is True
    assert filtered.get(("services", "chrony", "enableRTCTrimming")).value is False
    assert filtered.get(("services", "chrony", "directory")) is None
    assert filtered.get(("services", "chrony", "extraFlags")) is None


def test_chrony_scanner_ubuntu_layout_with_dropins(tmp_path: Path) -> None:
    _enable_unit(tmp_path, "chrony.service")
    chrony_dir = tmp_path / "etc/chrony"
    conf_d = chrony_dir / "conf.d"
    sources_d = chrony_dir / "sources.d"
    conf_d.mkdir(parents=True)
    sources_d.mkdir(parents=True)

    (chrony_dir / "chrony.conf").write_text(UBUNTU_CHRONY_CONF, encoding="utf-8")
    (conf_d / "README").write_text("server ignored.example.com\n", encoding="utf-8")
    (conf_d / "10-local.conf").write_text("allow 192.168.1.0/24\n", encoding="utf-8")
    (sources_d / "README").write_text("server ignored2.example.com\n", encoding="utf-8")
    (sources_d / "local.sources").write_text(
        "server 192.168.1.1 iburst\nrtcsync\n", encoding="utf-8"
    )
    default_dir = tmp_path / "etc/default"
    default_dir.mkdir(parents=True)
    (default_dir / "chrony").write_text(UBUNTU_DEFAULT_CHRONY, encoding="utf-8")

    # Runtime DHCP directory must be ignored even if present.
    run_dhcp = tmp_path / "run/chrony-dhcp"
    run_dhcp.mkdir(parents=True)
    (run_dhcp / "eth0.sources").write_text("server 10.0.0.1 iburst\n", encoding="utf-8")

    mod = chrony.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.servers == ["192.168.1.1"]
    assert mod.serverOption == "iburst"
    assert mod.enableRTCTrimming is False
    filtered, _ = filter_defaults(
        emit_config(mod, source="services.chrony", prefix=mod.prefix),
        mode=DefaultsMode.KEEP_ENABLE,
    )
    assert filtered.get(("services", "chrony", "serverOption")) is None
    assert mod.extraConfig is not None
    assert "allow 192.168.1.0/24" in mod.extraConfig
    assert "pool ntp.ubuntu.com iburst maxsources 4" in mod.extraConfig
    assert "ignored.example.com" not in mod.extraConfig
    assert "10.0.0.1" not in mod.extraConfig
    assert mod.extraFlags == []


def test_chrony_scanner_arch_layout(tmp_path: Path) -> None:
    _enable_unit(tmp_path, "chronyd.service")
    (tmp_path / "etc").mkdir(parents=True, exist_ok=True)
    (tmp_path / "etc/chrony.conf").write_text(ARCH_CHRONY_CONF, encoding="utf-8")

    mod = chrony.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.servers == []
    assert mod.enableRTCTrimming is None
    assert mod.extraConfig is None


def test_chrony_scanner_restricted_unit(tmp_path: Path) -> None:
    _enable_unit(tmp_path, "chronyd-restricted.service")

    mod = chrony.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True


def test_chrony_scanner_custom_nts_offline_autotrim_and_flags(tmp_path: Path) -> None:
    _enable_unit(tmp_path, "chronyd.service")
    etc = tmp_path / "etc"
    extra_dir = etc / "chrony-extra"
    extra_dir.mkdir(parents=True)

    (etc / "chrony.conf").write_text(
        "server time.cloudflare.com offline nts\n"
        "server nts.netnod.se offline nts\n"
        "server ntp.internal.lan iburst prefer minpoll 4\n"
        "driftfile /var/lib/custom-chrony/drift\n"
        "rtcfile /var/lib/custom-chrony/rtc\n"
        "rtcautotrim 10\n"
        "initstepslew 30 time.cloudflare.com nts.netnod.se\n"
        "include /etc/chrony-extra/*.conf\n",
        encoding="utf-8",
    )
    (extra_dir / "01-lan.conf").write_text(
        "local stratum 10\nallow 10.0.0.0/8\n", encoding="utf-8"
    )
    sysconfig = etc / "sysconfig"
    sysconfig.mkdir(parents=True)
    (sysconfig / "chronyd").write_text(
        'OPTIONS="-F 2 -u chrony -s -4"\n', encoding="utf-8"
    )

    mod = chrony.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.servers == ["time.cloudflare.com", "nts.netnod.se"]
    assert mod.serverOption == "offline"
    assert mod.enableNTS is True
    assert mod.enableRTCTrimming is None
    assert mod.autotrimThreshold == 10
    assert mod.directory == "/var/lib/custom-chrony"
    assert mod.initstepslew_enabled is True
    assert mod.initstepslew_threshold == 30
    assert mod.extraFlags == ["-s", "-4"]
    assert mod.extraConfig is not None
    assert "server ntp.internal.lan iburst prefer minpoll 4" in mod.extraConfig
    assert "local stratum 10" in mod.extraConfig
    assert "allow 10.0.0.0/8" in mod.extraConfig

    cfg = emit_config(mod, source="services.chrony", prefix=mod.prefix)
    assert cfg.get(("services", "chrony", "servers")).value == [
        "time.cloudflare.com",
        "nts.netnod.se",
    ]
    assert cfg.get(("services", "chrony", "serverOption")).value == "offline"
    assert cfg.get(("services", "chrony", "enableNTS")).value is True
    assert cfg.get(("services", "chrony", "autotrimThreshold")).value == 10
    assert (
        cfg.get(("services", "chrony", "directory")).value == "/var/lib/custom-chrony"
    )
    assert cfg.get(("services", "chrony", "initstepslew", "enabled")).value is True
    assert cfg.get(("services", "chrony", "initstepslew", "threshold")).value == 30
    assert cfg.get(("services", "chrony", "extraFlags")).value == ["-s", "-4"]


def test_chrony_scanner_omits_distro_path_directives(tmp_path: Path) -> None:
    _enable_unit(tmp_path, "chrony.service")
    chrony_dir = tmp_path / "etc" / "chrony"
    chrony_dir.mkdir(parents=True)
    (chrony_dir / "chrony.conf").write_text(
        "leapseclist /usr/share/zoneinfo/leap-seconds.list\n"
        "ntstrustedcerts 1 /etc/chrony/nts-bootstrap-ubuntu.crt\n"
        "ntstrustedcerts 2 /opt/certs/custom.crt\n"
        "makestep 1 3\n",
        encoding="utf-8",
    )

    mod = chrony.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.extraConfig == "ntstrustedcerts 2 /opt/certs/custom.crt\nmakestep 1 3"


def test_chrony_scanner_omits_distro_ntp_pools(tmp_path: Path) -> None:
    _enable_unit(tmp_path, "chrony.service")
    chrony_dir = tmp_path / "etc" / "chrony"
    chrony_dir.mkdir(parents=True)
    (chrony_dir / "chrony.conf").write_text(
        "pool 1.ntp.ubuntu.com iburst maxsources 1 nts prefer\n"
        "pool ntp-bootstrap.ubuntu.com iburst maxsources 1 nts certset 1\n"
        "pool 2.fedora.pool.ntp.org iburst\n"
        "pool 2.debian.pool.ntp.org iburst\n"
        "pool 2.arch.pool.ntp.org iburst\n"
        "pool custom.ntp.example iburst\n",
        encoding="utf-8",
    )

    mod = chrony.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.extraConfig == "pool custom.ntp.example iburst"


@pytest.mark.nix_eval
def test_chrony_fedora_rtcsync_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _enable_unit(tmp_path, "chronyd.service")
    (tmp_path / "etc").mkdir(parents=True, exist_ok=True)
    (tmp_path / "etc/chrony.conf").write_text(FEDORA_CHRONY_CONF, encoding="utf-8")

    mod = chrony.scan(SystemContext(tmp_path))
    assert mod is not None
    result = assert_nix_evaluates(mod)
    assert result.ok, result.error


@pytest.mark.nix_eval
def test_chrony_custom_options_evaluate_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _enable_unit(tmp_path, "chronyd.service")
    etc = tmp_path / "etc"
    etc.mkdir(parents=True, exist_ok=True)
    (etc / "chrony.conf").write_text(
        "server time.cloudflare.com offline nts\n"
        "server nts.netnod.se offline nts\n"
        "driftfile /var/lib/custom-chrony/drift\n"
        "rtcautotrim 15\n"
        "initstepslew 20 time.cloudflare.com nts.netnod.se\n"
        "allow 192.168.0.0/16\n",
        encoding="utf-8",
    )
    sysconfig = etc / "sysconfig"
    sysconfig.mkdir(parents=True)
    (sysconfig / "chronyd").write_text('OPTIONS="-F 2 -4"\n', encoding="utf-8")

    mod = chrony.scan(SystemContext(tmp_path))
    assert mod is not None
    result = assert_nix_evaluates(mod)
    assert result.ok, result.error
