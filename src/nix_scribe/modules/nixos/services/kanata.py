from nix_scribe.lib.asset import Asset
from nix_scribe.lib.nix_module import NixModule, option


class KanataKeyboardsEntry(NixModule):
    """Per-keyboard configuration entry under `services.kanata.keyboards`."""

    configFile: Asset | str = option()


class Kanata(NixModule, prefix="services.kanata", claims={"kanata"}):
    """Kanata keyboard remapper service configuration."""

    enable: bool = option(nix_default=False)
    keyboards: dict[str, KanataKeyboardsEntry] = option()
