from __future__ import annotations

from nix_scribe.tools.gen.cli import app
from nix_scribe.tools.gen.inspect import (
    format_inspection_json,
    format_inspection_text,
    inspect_prefix,
)
from nix_scribe.tools.gen.models import MappedType, OptionSummary, PrefixInspection
from nix_scribe.tools.gen.scaffold import (
    DEFAULT_MIN_SUBMODULE_OPTIONS,
    generate_module_source,
)
from nix_scribe.tools.gen.types import map_nix_type

__all__ = [
    "DEFAULT_MIN_SUBMODULE_OPTIONS",
    "MappedType",
    "OptionSummary",
    "PrefixInspection",
    "app",
    "format_inspection_json",
    "format_inspection_text",
    "generate_module_source",
    "inspect_prefix",
    "map_nix_type",
]
