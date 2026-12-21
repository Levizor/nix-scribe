"""Per-run coordination state shared across scanner phases."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from types import MappingProxyType
from typing import TYPE_CHECKING, TypeVar

from nix_scribe.lib.claims import ClaimRegistry

if TYPE_CHECKING:
    from nix_scribe.lib.nix_module import NixModule

M = TypeVar("M", bound="NixModule")


class ScanState:
    """Per-scan coordination state owned by ``NixScribe``.

    Holds typed resource claims and read-only, frozen snapshots of modules
    produced by earlier scanners in the current run.
    """

    def __init__(
        self,
        *,
        claims: ClaimRegistry | None = None,
        results: Mapping[str, NixModule | None] | Iterable[NixModule] | None = None,
    ) -> None:
        self.claims: ClaimRegistry = claims if claims is not None else ClaimRegistry()
        self._results: dict[str, NixModule | None] = {}
        if results is None:
            return
        if isinstance(results, Mapping):
            for name, mod in results.items():
                self.record_result(name, mod)
        else:
            for idx, mod in enumerate(results):
                base_key = mod.prefix or type(mod).__name__
                key = base_key if base_key not in self._results else f"{base_key}#{idx}"
                self.record_result(key, mod)

    @property
    def results(self) -> Mapping[str, NixModule | None]:
        """Read-only view of scanner results recorded so far."""
        return MappingProxyType(self._results)

    def record_result(self, scanner_name: str, result: NixModule | None) -> None:
        """Freezes and records the outcome of a scanner for downstream phases."""
        if result is not None:
            result.freeze()
        self._results[scanner_name] = result

    def get(self, module_type: type[M]) -> M | None:
        """Returns the first recorded result matching ``module_type``, or None."""
        for mod in self._results.values():
            if isinstance(mod, module_type):
                return mod
        return None

    def of_type(self, module_type: type[M]) -> tuple[M, ...]:
        """Returns all recorded results matching ``module_type`` in scan order."""
        return tuple(
            mod for mod in self._results.values() if isinstance(mod, module_type)
        )

    def has(self, module_type: type[NixModule]) -> bool:
        """Returns True if any recorded result matches ``module_type``."""
        return self.get(module_type) is not None
