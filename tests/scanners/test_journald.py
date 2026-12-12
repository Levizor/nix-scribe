from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.scanners.services.journald import journald
from nix_scribe.tools.eval import NixEvalResult

STOCK_JOURNALD_CONF = """\
#  This file is part of systemd.
#
# See journald.conf(5) for details.

[Journal]
#Storage=auto
#Compress=yes
#Seal=yes
#SplitMode=uid
#SyncIntervalSec=5m
#RateLimitIntervalSec=30s
#RateLimitBurst=10000
#SystemMaxUse=
#SystemKeepFree=
#SystemMaxFileSize=
#MaxRetentionSec=
#ForwardToSyslog=no
#ForwardToKMsg=no
#ForwardToConsole=no
#ForwardToWall=yes
#TTYPath=/dev/console
#Audit=yes
"""

CUSTOM_JOURNALD_CONF = """\
[Journal]
Storage=persistent
Compress=yes
SystemMaxUse=500M
MaxRetentionSec=1month
RateLimitIntervalSec=30s
RateLimitBurst=1000
ForwardToConsole=true
TTYPath=/dev/tty12
Audit=no
"""


def test_journald_scanner_empty(tmp_path: Path) -> None:
    context = SystemContext(tmp_path)
    assert journald.scan(context) is None


def test_journald_scanner_stock_commented_config(tmp_path: Path) -> None:
    systemd_dir = tmp_path / "etc" / "systemd"
    systemd_dir.mkdir(parents=True)
    (systemd_dir / "journald.conf").write_text(STOCK_JOURNALD_CONF, encoding="utf-8")

    assert journald.scan(SystemContext(tmp_path)) is None


def test_journald_scanner_custom_config(tmp_path: Path) -> None:
    systemd_dir = tmp_path / "etc" / "systemd"
    systemd_dir.mkdir(parents=True)
    (systemd_dir / "journald.conf").write_text(CUSTOM_JOURNALD_CONF, encoding="utf-8")

    mod = journald.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.settings_Journal == {
        "Storage": "persistent",
        "Compress": "yes",
        "SystemMaxUse": "500M",
        "MaxRetentionSec": "1month",
        "RateLimitIntervalSec": "30s",
        "RateLimitBurst": 1000,
        "ForwardToConsole": True,
        "TTYPath": "/dev/tty12",
        "Audit": "no",
    }
    assert mod.resolve_claims() == set()

    cfg = emit_config(mod, source="services.journald", prefix=mod.prefix)
    assert (
        cfg.get(("services", "journald", "settings", "Journal", "Storage")).value
        == "persistent"
    )
    assert (
        cfg.get(("services", "journald", "settings", "Journal", "RateLimitBurst")).value
        == 1000
    )
    assert (
        cfg.get(
            ("services", "journald", "settings", "Journal", "ForwardToConsole")
        ).value
        is True
    )
    assert (
        cfg.get(("services", "journald", "settings", "Journal", "SystemMaxUse")).value
        == "500M"
    )


def test_journald_scanner_dropin_precedence_and_suffix(tmp_path: Path) -> None:
    systemd_dir = tmp_path / "etc" / "systemd"
    dropin_dir = systemd_dir / "journald.conf.d"
    dropin_dir.mkdir(parents=True)

    (systemd_dir / "journald.conf").write_text(
        "[Journal]\nStorage=auto\nSystemMaxUse=1G\n",
        encoding="utf-8",
    )
    (dropin_dir / "10-storage.conf").write_text(
        "[Journal]\nStorage=volatile\nRuntimeMaxUse=200M\n",
        encoding="utf-8",
    )
    (dropin_dir / "20-override.conf").write_text(
        "[Journal]\nStorage=persistent\nSystemMaxUse=500M\n",
        encoding="utf-8",
    )
    (dropin_dir / "99-ignored.bak").write_text(
        "[Journal]\nStorage=none\n",
        encoding="utf-8",
    )

    mod = journald.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.settings_Journal == {
        "Storage": "persistent",
        "SystemMaxUse": "500M",
        "RuntimeMaxUse": "200M",
    }


def test_journald_scanner_ignores_unrelated_section(tmp_path: Path) -> None:
    systemd_dir = tmp_path / "etc" / "systemd"
    systemd_dir.mkdir(parents=True)
    (systemd_dir / "journald.conf").write_text(
        "[Other]\nStorage=persistent\n",
        encoding="utf-8",
    )

    assert journald.scan(SystemContext(tmp_path)) is None


def test_journald_scanner_malformed_ini_returns_none(tmp_path: Path) -> None:
    systemd_dir = tmp_path / "etc" / "systemd"
    systemd_dir.mkdir(parents=True)
    (systemd_dir / "journald.conf").write_text(
        "Storage=persistent\n",
        encoding="utf-8",
    )

    assert journald.scan(SystemContext(tmp_path)) is None


@pytest.mark.nix_eval
def test_journald_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    systemd_dir = tmp_path / "etc" / "systemd"
    dropin_dir = systemd_dir / "journald.conf.d"
    dropin_dir.mkdir(parents=True)

    (systemd_dir / "journald.conf").write_text(CUSTOM_JOURNALD_CONF, encoding="utf-8")
    (dropin_dir / "10-storage.conf").write_text(
        "[Journal]\nStorage=volatile\nRuntimeMaxUse=128M\n",
        encoding="utf-8",
    )

    mod = journald.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
