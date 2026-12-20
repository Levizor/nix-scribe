"""Per-run coordination state shared across scanner phases."""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import TYPE_CHECKING

from nix_scribe.lib.claims import ClaimRegistry

if TYPE_CHECKING:
    from nix_scribe.lib.nix_module import NixModule


class ScanState:
    """Mutable per-scan coordination state owned by ``NixScribe``.

    Holds typed resource claims and a read-only view of results produced by
    earlier scanners in the current run.
    """

    def __init__(
        self,
        *,
        claims: ClaimRegistry | None = None,
        results: Mapping[str, NixModule | None] | None = None,
    ) -> None:
        self.claims: ClaimRegistry = claims if claims is not None else ClaimRegistry()
        self._results: dict[str, NixModule | None] = (
            dict(results) if results is not None else {}
        )

    @property
    def results(self) -> Mapping[str, NixModule | None]:
        """Read-only view of scanner results recorded so far."""
        return MappingProxyType(self._results)

    def record_result(self, scanner_name: str, result: NixModule | None) -> None:
        """Records the outcome of a scanner for downstream phases."""
        self._results[scanner_name] = result

    def get_result(self, scanner_name: str) -> NixModule | None:
        """Returns the recorded result for a scanner, or None if absent/skipped."""
        return self._results.get(scanner_name)
