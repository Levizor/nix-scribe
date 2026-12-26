from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class Shells(NixModule, prefix="environment"):
    """Permissible login shells for user accounts."""

    shells: Any = option(arguments={"pkgs"})
