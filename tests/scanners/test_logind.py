from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.scanners.services.logind import logind
from nix_scribe.tools.eval import NixEvalResult

STOCK_LOGIND_CONF = """\
#  This file is part of systemd.
#
# See logind.conf(5) for details.

[Login]
#NAutoVTs=6
#ReserveVT=6
#KillUserProcesses=no
#KillOnlyUsers=
#KillExcludeUsers=root
#HandlePowerKey=poweroff
#HandleLidSwitch=suspend
#IdleAction=ignore
#IdleActionSec=30min
#RuntimeDirectorySize=10%
"""

CUSTOM_LOGIND_CONF = """\
[Login]
HandlePowerKey=ignore
HandleLidSwitch=suspend
KillUserProcesses=yes
NAutoVTs=4
RuntimeDirectorySize=20%
IdleActionSec=15min
KillExcludeUsers=
"""


def test_logind_scanner_empty(tmp_path: Path) -> None:
    context = SystemContext(tmp_path)
    assert logind.scan(context) is None


def test_logind_scanner_stock_commented_config(tmp_path: Path) -> None:
    systemd_dir = tmp_path / "etc" / "systemd"
    systemd_dir.mkdir(parents=True)
    (systemd_dir / "logind.conf").write_text(STOCK_LOGIND_CONF, encoding="utf-8")

    assert logind.scan(SystemContext(tmp_path)) is None


def test_logind_scanner_custom_config(tmp_path: Path) -> None:
    systemd_dir = tmp_path / "etc" / "systemd"
    systemd_dir.mkdir(parents=True)
    (systemd_dir / "logind.conf").write_text(CUSTOM_LOGIND_CONF, encoding="utf-8")

    mod = logind.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.settings_Login == {
        "HandlePowerKey": "ignore",
        "HandleLidSwitch": "suspend",
        "KillUserProcesses": True,
        "NAutoVTs": 4,
        "RuntimeDirectorySize": "20%",
        "IdleActionSec": "15min",
        "KillExcludeUsers": "",
    }
    assert mod.resolve_claims() == set()

    cfg = emit_config(mod, source="services.logind", prefix=mod.prefix)
    assert (
        cfg.get(("services", "logind", "settings", "Login", "HandlePowerKey")).value
        == "ignore"
    )
    assert (
        cfg.get(("services", "logind", "settings", "Login", "KillUserProcesses")).value
        is True
    )
    assert cfg.get(("services", "logind", "settings", "Login", "NAutoVTs")).value == 4
    assert (
        cfg.get(
            ("services", "logind", "settings", "Login", "RuntimeDirectorySize")
        ).value
        == "20%"
    )


def test_logind_scanner_dropin_precedence_and_suffix(tmp_path: Path) -> None:
    systemd_dir = tmp_path / "etc" / "systemd"
    dropin_dir = systemd_dir / "logind.conf.d"
    dropin_dir.mkdir(parents=True)

    (systemd_dir / "logind.conf").write_text(
        "[Login]\nHandleLidSwitch=suspend\nKillUserProcesses=yes\n",
        encoding="utf-8",
    )
    (dropin_dir / "10-lid.conf").write_text(
        "[Login]\nHandleLidSwitch=ignore\nHandleLidSwitchDocked=ignore\n",
        encoding="utf-8",
    )
    (dropin_dir / "20-override.conf").write_text(
        "[Login]\nHandleLidSwitch=lock\nKillUserProcesses=no\n",
        encoding="utf-8",
    )
    (dropin_dir / "99-ignored.bak").write_text(
        "[Login]\nHandleLidSwitch=poweroff\n",
        encoding="utf-8",
    )

    mod = logind.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.settings_Login == {
        "HandleLidSwitch": "lock",
        "HandleLidSwitchDocked": "ignore",
        "KillUserProcesses": False,
    }


def test_logind_scanner_invalid_kill_user_processes_skipped(tmp_path: Path) -> None:
    systemd_dir = tmp_path / "etc" / "systemd"
    systemd_dir.mkdir(parents=True)
    (systemd_dir / "logind.conf").write_text(
        "[Login]\nKillUserProcesses=invalid\n",
        encoding="utf-8",
    )

    assert logind.scan(SystemContext(tmp_path)) is None


def test_logind_scanner_malformed_ini_returns_none(tmp_path: Path) -> None:
    systemd_dir = tmp_path / "etc" / "systemd"
    systemd_dir.mkdir(parents=True)
    (systemd_dir / "logind.conf").write_text(
        "HandleLidSwitch=ignore\n",
        encoding="utf-8",
    )

    assert logind.scan(SystemContext(tmp_path)) is None


@pytest.mark.nix_eval
def test_logind_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    systemd_dir = tmp_path / "etc" / "systemd"
    dropin_dir = systemd_dir / "logind.conf.d"
    dropin_dir.mkdir(parents=True)

    (systemd_dir / "logind.conf").write_text(CUSTOM_LOGIND_CONF, encoding="utf-8")
    (dropin_dir / "10-lid.conf").write_text(
        "[Login]\nHandleLidSwitch=ignore\nHandleLidSwitchExternalPower=lock\n",
        encoding="utf-8",
    )

    mod = logind.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
