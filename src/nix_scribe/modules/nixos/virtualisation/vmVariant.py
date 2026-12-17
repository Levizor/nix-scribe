from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class VmVariant(NixModule, prefix="virtualisation.vmVariant"):
    virtualisation: dict[str, Any] = option(inline=True)
