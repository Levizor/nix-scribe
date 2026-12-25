from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class AutoCpufreq(
    NixModule,
    prefix="services.auto-cpufreq",
    claims={"auto-cpufreq"},
):
    """auto-cpufreq daemon NixOS configuration."""

    enable: bool = option(nix_default=False)
    settings: dict[str, dict[str, Any]] = option()
