"""Scan Vixie cron / cronie service and system crontabs across distros.

Checks `cron.service` (Ubuntu), `crond.service` (Fedora), and `cronie.service`
(Arch/Ubuntu), then parses `/etc/crontab` and drop-in files under `/etc/cron.d/`.
`MAILTO` is read from `/etc/crontab` only because drop-in env vars are file-scoped;
`SHELL`, `PATH`, and `NIX_CONF_DIR` are omitted because NixOS generates them itself.
"""

import posixpath

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.cron import parse_crontab
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.cron import Cron

cron = Scanner("services.cron", phase=ScannerPhase.NORMAL)

UNIT_NAMES = ["cron.service", "crond.service", "cronie.service"]
SYSTEM_CRONTAB_PATH = "/etc/crontab"
CRON_D_DIR = "/etc/cron.d"

_IGNORED_SUFFIXES = (
    "~",
    ".bak",
    ".dpkg-old",
    ".dpkg-dist",
    ".dpkg-new",
    ".dpkg-tmp",
    ".ucf-old",
    ".ucf-dist",
    ".ucf-new",
    ".rpmnew",
    ".rpmsave",
    ".rpmorig",
)

# Debian/Ubuntu stock crontab/cron.d entries invoke FHS paths or SysV shims absent on NixOS.
_DISTRO_JOB_MARKERS = (
    "run-parts --report /etc/cron.",
    "run-parts /etc/cron.",
    "/usr/sbin/anacron",
    "/etc/init.d/anacron",
    "/usr/libexec/e2fsprogs/e2scrub_all_cron",
    "/sbin/e2scrub_all",
    "/etc/cron.daily/popularity-contest",
)


def _is_valid_dropin(name: str) -> bool:
    # Skip Debian .placeholder dotfiles and packaging backups ignored by cron.
    if not name or name.startswith(".") or name.startswith("#"):
        return False
    return not name.endswith(_IGNORED_SUFFIXES)


def _is_distro_boilerplate_job(job: str) -> bool:
    return any(marker in job for marker in _DISTRO_JOB_MARKERS)


@cron.scanner()
def scan(context: SystemContext) -> Cron | None:
    if not any(context.systemctl.is_enabled(unit) for unit in UNIT_NAMES):
        return None

    reader = ConfigReader(context, parse_crontab, normalize=False)

    mailto: str | None = None
    jobs: list[str] = []

    if context.is_file(SYSTEM_CRONTAB_PATH):
        crontab = reader.read_config(SYSTEM_CRONTAB_PATH)
        env = crontab.get("env", {})
        if "MAILTO" in env:
            mailto = env["MAILTO"]
        jobs.extend(crontab.get("jobs", []))

    if context.is_dir(CRON_D_DIR):
        for entry in context.list_directory(CRON_D_DIR):
            if not _is_valid_dropin(entry):
                continue
            dropin_path = posixpath.join(CRON_D_DIR, entry)
            if not context.is_file(dropin_path):
                continue
            dropin = reader.read_config(dropin_path)
            jobs.extend(dropin.get("jobs", []))

    jobs = [job for job in jobs if not _is_distro_boilerplate_job(job)]

    mod = Cron(enable=True)
    if mailto is not None:
        mod.mailto = mailto
    if jobs:
        mod.systemCronJobs = jobs
    return mod
