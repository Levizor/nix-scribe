from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class KeydKeyboardsEntry(NixModule):
    """Per-file keyd keyboard configuration entry."""

    extraConfig: str = option(nix_default="")
    ids: list[str] = option(nix_default=["*"])
    settings: dict[str, Any] = option()


class Keyd(
    NixModule,
    prefix="services.keyd",
    claims={"keyd"},
):
    """services.keyd configuration."""

    enable: bool = option(nix_default=False)
    keyboards: dict[str, KeydKeyboardsEntry] = option()
