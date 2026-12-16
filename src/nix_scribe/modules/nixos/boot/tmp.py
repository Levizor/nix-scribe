from nix_scribe.lib.nix_module import NixModule, option


class Tmp(NixModule, prefix="boot.tmp"):
    """Temporary directory (/tmp) boot configuration."""

    cleanOnBoot: bool = option(nix_default=False)
    tmpfsHugeMemoryPages: str = option(nix_default="never")
    tmpfsSize: str | int = option(nix_default="50%")
    useTmpfs: bool = option(nix_default=False)
