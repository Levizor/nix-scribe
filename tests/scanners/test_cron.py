from collections.abc import Callable
from pathlib import Path

import pytest
from nix_scribe_tools.eval import NixEvalResult

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.scanners.services.cron import cron

SAMPLE_CRONTAB = """\
# /etc/crontab
SHELL=/bin/sh
PATH=/usr/sbin:/usr/bin:/sbin:/bin
MAILTO=admin@example.com

0 3 * * * root /usr/local/bin/backup.sh
"""

SAMPLE_DROPIN = """\
# Run the hourly jobs
SHELL=/bin/bash
PATH=/sbin:/bin:/usr/sbin:/usr/bin
MAILTO=root
01 * * * * root run-parts /etc/cron.hourly
"""


def _enable_unit(root: Path, unit: str) -> None:
    unit_file = root / "usr" / "lib" / "systemd" / "system" / unit
    unit_file.parent.mkdir(parents=True, exist_ok=True)
    unit_file.write_text("[Unit]\nDescription=Cron\n", encoding="utf-8")

    wants_dir = root / "etc" / "systemd" / "system" / "multi-user.target.wants"
    wants_dir.mkdir(parents=True, exist_ok=True)
    (wants_dir / unit).symlink_to(f"/usr/lib/systemd/system/{unit}")


def test_cron_scanner_empty(tmp_path: Path) -> None:
    assert cron.scan(SystemContext(tmp_path)) is None


def test_cron_scanner_comment_only_crontab_without_unit(tmp_path: Path) -> None:
    etc = tmp_path / "etc"
    etc.mkdir(parents=True)
    (etc / "crontab").write_text(
        "# /etc/crontab: configuration file for cron\n# m h dom mon dow user command\n",
        encoding="utf-8",
    )

    assert cron.scan(SystemContext(tmp_path)) is None


@pytest.mark.parametrize("unit", ["cron.service", "crond.service", "cronie.service"])
def test_cron_scanner_enabled_unit_only(tmp_path: Path, unit: str) -> None:
    _enable_unit(tmp_path, unit)

    mod = cron.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.mailto is None
    assert mod.systemCronJobs == []
    assert mod.resolve_claims() == {"cron", "cronie"}


def test_cron_scanner_crontab_and_dropins(tmp_path: Path) -> None:
    _enable_unit(tmp_path, "crond.service")
    etc = tmp_path / "etc"
    cron_d = etc / "cron.d"
    cron_d.mkdir(parents=True)

    (etc / "crontab").write_text(SAMPLE_CRONTAB, encoding="utf-8")
    (cron_d / "0hourly").write_text(SAMPLE_DROPIN, encoding="utf-8")
    (cron_d / ".placeholder").write_text(
        "0 0 * * * root /bin/ignored\n", encoding="utf-8"
    )
    (cron_d / "backup.rpmnew").write_text(
        "0 0 * * * root /bin/ignored\n", encoding="utf-8"
    )
    (cron_d / "old~").write_text("0 0 * * * root /bin/ignored\n", encoding="utf-8")
    (cron_d / "zz-report").write_text(
        "@weekly root /usr/local/bin/report.sh\n", encoding="utf-8"
    )

    mod = cron.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    # Drop-in MAILTO=root must not override /etc/crontab's global MAILTO.
    assert mod.mailto == "admin@example.com"
    assert mod.systemCronJobs == [
        "0 3 * * * root /usr/local/bin/backup.sh",
        "@weekly root /usr/local/bin/report.sh",
    ]
    assert mod.resolve_claims() == {"cron", "cronie"}

    cfg = emit_config(mod, source="services.cron", prefix=mod.prefix)
    assert cfg.get(("services", "cron", "enable")).value is True
    assert cfg.get(("services", "cron", "mailto")).value == "admin@example.com"
    assert cfg.get(("services", "cron", "systemCronJobs")).value == mod.systemCronJobs


def test_cron_scanner_empty_mailto_preserved(tmp_path: Path) -> None:
    _enable_unit(tmp_path, "cron.service")
    etc = tmp_path / "etc"
    etc.mkdir(parents=True, exist_ok=True)
    (etc / "crontab").write_text(
        'MAILTO=""\n0 4 * * * root /usr/local/bin/clean.sh\n',
        encoding="utf-8",
    )

    mod = cron.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.mailto == ""
    assert mod.systemCronJobs == ["0 4 * * * root /usr/local/bin/clean.sh"]


def test_cron_scanner_filters_debian_boilerplate_jobs(tmp_path: Path) -> None:
    _enable_unit(tmp_path, "cron.service")
    etc = tmp_path / "etc"
    cron_d = etc / "cron.d"
    cron_d.mkdir(parents=True)
    (etc / "crontab").write_text(
        "17 * * * * root cd / && run-parts --report /etc/cron.hourly\n"
        "25 6 * * * root test -x /usr/sbin/anacron || { cd / && run-parts --report /etc/cron.daily; }\n"
        "0 5 * * * root /usr/local/bin/custom.sh\n",
        encoding="utf-8",
    )
    (cron_d / "e2scrub_all").write_text(
        "30 3 * * 0 root test -e /run/systemd/system || SERVICE_MODE=1 /usr/libexec/e2fsprogs/e2scrub_all_cron\n"
        "10 3 * * * root test -e /run/systemd/system || SERVICE_MODE=1 /sbin/e2scrub_all -A -r\n",
        encoding="utf-8",
    )
    (cron_d / "popularity-contest").write_text(
        "43 16 * * * root test -x /etc/cron.daily/popularity-contest && /etc/cron.daily/popularity-contest --crond\n",
        encoding="utf-8",
    )

    mod = cron.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.systemCronJobs == ["0 5 * * * root /usr/local/bin/custom.sh"]


def test_cron_scanner_ignores_dropins_when_unit_disabled(tmp_path: Path) -> None:
    cron_d = tmp_path / "etc" / "cron.d"
    cron_d.mkdir(parents=True)
    (tmp_path / "etc" / "crontab").write_text(SAMPLE_CRONTAB, encoding="utf-8")
    (cron_d / "e2scrub_all").write_text(SAMPLE_DROPIN, encoding="utf-8")

    assert cron.scan(SystemContext(tmp_path)) is None


@pytest.mark.nix_eval
def test_cron_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _enable_unit(tmp_path, "cron.service")
    etc = tmp_path / "etc"
    cron_d = etc / "cron.d"
    cron_d.mkdir(parents=True)
    (etc / "crontab").write_text(SAMPLE_CRONTAB, encoding="utf-8")
    (cron_d / "0hourly").write_text(SAMPLE_DROPIN, encoding="utf-8")

    mod = cron.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
