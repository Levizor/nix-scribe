from __future__ import annotations

from nix_scribe.tools.defaults.cli import app
from nix_scribe.tools.defaults.extract import (
    DEFAULT_OUTPUT_PATH,
    EXTRACT_NIX_PATH,
    MAX_ATTRSET_DEPTH,
    build_defaults_spec,
    collect_contract_option_paths,
    diff_defaults,
    extract_nixos_defaults,
    flatten_default_entries,
    format_defaults_json,
    is_valid_primitive,
)

__all__ = [
    "DEFAULT_OUTPUT_PATH",
    "EXTRACT_NIX_PATH",
    "MAX_ATTRSET_DEPTH",
    "app",
    "build_defaults_spec",
    "collect_contract_option_paths",
    "diff_defaults",
    "extract_nixos_defaults",
    "flatten_default_entries",
    "format_defaults_json",
    "is_valid_primitive",
]
