"""Scan auto-cpufreq daemon enablement and `/etc/auto-cpufreq.conf`.

Checks `auto-cpufreq.service` enablement across distros (including Arch AUR) and
reads `/etc/auto-cpufreq.conf` INI sections (`charger`, `battery`) into
`services.auto-cpufreq.settings`, matching NixOS `pkgs.formats.ini { }`.
"""

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.ini import parse_ini
from nix_scribe.lib.parsers.parser import ConfigReader
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.auto_cpufreq import AutoCpufreq

auto_cpufreq = Scanner("services.auto-cpufreq", phase=ScannerPhase.NORMAL)

AUTO_CPUFREQ_UNIT = "auto-cpufreq.service"
AUTO_CPUFREQ_CONFIG_PATH = "/etc/auto-cpufreq.conf"


@auto_cpufreq.scanner()
def scan(context: SystemContext) -> AutoCpufreq | None:
    if not context.systemctl.is_enabled(AUTO_CPUFREQ_UNIT):
        return None

    mod = AutoCpufreq(enable=True)
    if not context.path_exists(AUTO_CPUFREQ_CONFIG_PATH):
        return mod

    reader = ConfigReader(context, parse_ini, normalize=True)
    parsed = reader.read_config(AUTO_CPUFREQ_CONFIG_PATH)
    settings = {section: values for section, values in parsed.items() if values}
    if settings:
        mod.settings = settings

    return mod
