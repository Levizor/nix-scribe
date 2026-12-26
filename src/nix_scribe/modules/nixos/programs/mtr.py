from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class Mtr(NixModule, prefix="programs.mtr", claims={"mtr"}):
    """mtr network diagnostics tool configuration."""

    enable: bool = option(nix_default=False)
    package: Any = option(arguments={"pkgs"}, claims={"mtr-gui"})
