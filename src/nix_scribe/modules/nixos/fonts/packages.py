from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class Fonts(NixModule, prefix="fonts"):
    """Primary font packages"""

    packages: Any = option(arguments={"pkgs"})
