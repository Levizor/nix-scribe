from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class MappedType:
    """Mapped Python type information derived from a NixOS option type description."""

    annotation: str
    requires_any: bool = False
    requires_pkgs: bool = False


@dataclass(frozen=True)
class OptionSummary:
    """Structured metadata summary for a single NixOS option."""

    path: str
    type: str
    default: str | None = None
    example: str | None = None
    description: str | None = None
    read_only: bool = False
    declarations: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "type": self.type,
            "default": self.default,
            "example": self.example,
            "description": self.description,
            "read_only": self.read_only,
            "declarations": list(self.declarations),
        }


@dataclass(frozen=True)
class PrefixInspection:
    """Inspection report for all NixOS options under a given prefix."""

    prefix: str
    declarations: tuple[str, ...]
    options: tuple[OptionSummary, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "prefix": self.prefix,
            "option_count": len(self.options),
            "declarations": list(self.declarations),
            "options": [opt.to_dict() for opt in self.options],
        }
