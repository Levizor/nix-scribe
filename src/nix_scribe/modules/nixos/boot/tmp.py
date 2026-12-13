from nix_scribe.lib.nix_module import NixModule, option


class Tmp(NixModule, prefix="boot.tmp"):
    """Temporary directory (/tmp) boot configuration."""

    cleanOnBoot: bool = option()
    tmpfsHugeMemoryPages: str = option()
    tmpfsSize: str | int = option()
    useTmpfs: bool = option()
