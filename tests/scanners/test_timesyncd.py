from collections.abc import Callable
from pathlib import Path

import pytest
from nix_scribe_tools.eval import NixEvalResult

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.scanners.services.timesyncd import timesyncd

ARCH_DEFAULT_TIMESYNCD = """\
# Entries in this file show the compile time defaults.
[Time]
#NTP=
#FallbackNTP=0.arch.pool.ntp.org 1.arch.pool.ntp.org 2.arch.pool.ntp.org 3.arch.pool.ntp.org
#RootDistanceMaxSec=5
#PollIntervalMinSec=32
#PollIntervalMaxSec=2048
#ConnectionRetrySec=30
#SaveIntervalSec=60
"""

CUSTOM_TIMESYNCD = """\
[Time]
NTP=0.pool.ntp.org 1.pool.ntp.org
FallbackNTP=time.cloudflare.com time.google.com
RootDistanceMaxSec=5
PollIntervalMinSec=32
PollIntervalMaxSec=180
ConnectionRetrySec=15
SaveIntervalSec=60
"""


def _install_unit(root: Path, *, enabled: bool = False, masked: bool = False) -> None:
    if masked:
        etc_unit = root / "etc" / "systemd" / "system" / "systemd-timesyncd.service"
        etc_unit.parent.mkdir(parents=True, exist_ok=True)
        etc_unit.symlink_to("/dev/null")
        return

    unit_file = (
        root / "usr" / "lib" / "systemd" / "system" / "systemd-timesyncd.service"
    )
    unit_file.parent.mkdir(parents=True, exist_ok=True)
    unit_file.write_text("[Unit]\nDescription=Network Time Synchronization\n")

    if enabled:
        wants_dir = root / "etc" / "systemd" / "system" / "sysinit.target.wants"
        wants_dir.mkdir(parents=True, exist_ok=True)
        (wants_dir / "systemd-timesyncd.service").symlink_to(
            "/usr/lib/systemd/system/systemd-timesyncd.service"
        )


def test_timesyncd_empty_root(tmp_path: Path) -> None:
    assert timesyncd.scan(SystemContext(tmp_path)) is None


def test_timesyncd_config_without_unit_returns_none(tmp_path: Path) -> None:
    conf = tmp_path / "etc" / "systemd" / "timesyncd.conf"
    conf.parent.mkdir(parents=True, exist_ok=True)
    conf.write_text(CUSTOM_TIMESYNCD, encoding="utf-8")

    assert timesyncd.scan(SystemContext(tmp_path)) is None


def test_timesyncd_masked_emits_false(tmp_path: Path) -> None:
    _install_unit(tmp_path, masked=True)

    mod = timesyncd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is False
    assert mod.resolve_claims() == set()

    cfg = emit_config(mod, source="services.timesyncd", prefix=mod.prefix)
    assert cfg.get(("services", "timesyncd", "enable")).value is False


def test_timesyncd_disabled_emits_false(tmp_path: Path) -> None:
    _install_unit(tmp_path, enabled=False)

    mod = timesyncd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is False


def test_timesyncd_enabled_with_comments_only(tmp_path: Path) -> None:
    _install_unit(tmp_path, enabled=True)
    conf = tmp_path / "etc" / "systemd" / "timesyncd.conf"
    conf.parent.mkdir(parents=True, exist_ok=True)
    conf.write_text(ARCH_DEFAULT_TIMESYNCD, encoding="utf-8")

    assert timesyncd.scan(SystemContext(tmp_path)) is None


def test_timesyncd_enabled_via_alias_symlink_with_config(tmp_path: Path) -> None:
    _install_unit(tmp_path, enabled=False)
    alias_link = (
        tmp_path
        / "etc"
        / "systemd"
        / "system"
        / "dbus-org.freedesktop.timesync1.service"
    )
    alias_link.parent.mkdir(parents=True, exist_ok=True)
    alias_link.symlink_to("/usr/lib/systemd/system/systemd-timesyncd.service")

    # Without custom [Time] settings, alias enablement alone is omitted.
    assert timesyncd.scan(SystemContext(tmp_path)) is None

    conf = tmp_path / "etc" / "systemd" / "timesyncd.conf"
    conf.parent.mkdir(parents=True, exist_ok=True)
    conf.write_text("[Time]\nNTP=ntp.example.org\n", encoding="utf-8")

    mod = timesyncd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is None
    assert mod.servers == ["ntp.example.org"]


def test_timesyncd_full_config_and_dropin_override(tmp_path: Path) -> None:
    _install_unit(tmp_path, enabled=True)
    conf = tmp_path / "etc" / "systemd" / "timesyncd.conf"
    conf.parent.mkdir(parents=True, exist_ok=True)
    conf.write_text(CUSTOM_TIMESYNCD, encoding="utf-8")

    dropin_dir = tmp_path / "etc" / "systemd" / "timesyncd.conf.d"
    dropin_dir.mkdir(parents=True)
    (dropin_dir / "10-override.conf").write_text(
        "[Time]\nNTP=ntp.internal.example\nFallbackNTP=\nPollIntervalMaxSec=360\n",
        encoding="utf-8",
    )
    (dropin_dir / "99-ignored.txt").write_text(
        "[Time]\nPollIntervalMaxSec=999\n",
        encoding="utf-8",
    )

    mod = timesyncd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is None
    assert mod.servers == ["ntp.internal.example"]
    assert not mod.fallbackServers
    assert mod.settings_Time == {
        "FallbackNTP": "",
        "RootDistanceMaxSec": 5,
        "PollIntervalMinSec": 32,
        "PollIntervalMaxSec": 360,
        "ConnectionRetrySec": 15,
        "SaveIntervalSec": 60,
    }
    assert "NTP" not in mod.settings_Time

    cfg = emit_config(mod, source="services.timesyncd", prefix=mod.prefix)
    assert cfg.get(("services", "timesyncd", "enable")) is None
    assert cfg.get(("services", "timesyncd", "servers")).value == [
        "ntp.internal.example"
    ]
    assert cfg.get(("services", "timesyncd", "settings", "Time")) is None
    assert (
        cfg.get(("services", "timesyncd", "settings", "Time", "FallbackNTP")).value
        == ""
    )
    assert (
        cfg.get(
            ("services", "timesyncd", "settings", "Time", "PollIntervalMaxSec")
        ).value
        == 360
    )


def test_timesyncd_empty_ntp_list_preserved(tmp_path: Path) -> None:
    _install_unit(tmp_path, enabled=True)
    conf = tmp_path / "etc" / "systemd" / "timesyncd.conf"
    conf.parent.mkdir(parents=True, exist_ok=True)
    conf.write_text("[Time]\nNTP=\n", encoding="utf-8")

    mod = timesyncd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert not mod.servers
    assert mod.settings_Time == {"NTP": ""}

    cfg = emit_config(mod, source="services.timesyncd", prefix=mod.prefix)
    rec = cfg.get(("services", "timesyncd", "settings", "Time", "NTP"))
    assert rec is not None
    assert rec.value == ""


@pytest.mark.nix_eval
def test_timesyncd_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _install_unit(tmp_path, enabled=True)
    conf = tmp_path / "etc" / "systemd" / "timesyncd.conf"
    conf.parent.mkdir(parents=True, exist_ok=True)
    conf.write_text(CUSTOM_TIMESYNCD, encoding="utf-8")

    dropin_dir = tmp_path / "etc" / "systemd" / "timesyncd.conf.d"
    dropin_dir.mkdir(parents=True)
    (dropin_dir / "10-reset-fallback.conf").write_text(
        "[Time]\nFallbackNTP=\n",
        encoding="utf-8",
    )

    mod = timesyncd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok


@pytest.mark.nix_eval
def test_timesyncd_disabled_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _install_unit(tmp_path, enabled=False)

    mod = timesyncd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
