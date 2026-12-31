"""Per-run coordination state shared across scanner phases."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, TypeVar

from nix_scribe.lib.claims import ClaimRegistry
from nix_scribe.lib.diagnostics import Diagnostic, Diagnostics, Severity

if TYPE_CHECKING:
    from nix_scribe.lib.nix_module import NixModule

M = TypeVar("M", bound="NixModule")


class ScanStatus(StrEnum):
    """Explicit execution outcome for a scanner in a scan run."""

    CONFIGURED = "configured"
    NOT_DETECTED = "not_detected"
    ALL_DEFAULTS = "all_defaults"
    SECRETS_STRIPPED = "secrets_stripped"
    PERMISSION_DENIED = "permission_denied"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class ScannerRecord:
    """Recorded outcome and optional frozen module for a single scanner."""

    name: str
    status: ScanStatus
    module: NixModule | None = None
    error: str | None = None
    denied_paths: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PackageSummary:
    """Materialized package resolution counts for summary reporting."""

    resolved: int
    explicit: int
    preinstalled: int
    claimed: int
    unmapped: int


@dataclass(frozen=True, slots=True)
class ScanSummary:
    """Immutable snapshot of a completed scan run for UI rendering and reporting."""

    root: Path
    os_info: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    package_managers: tuple[str, ...] | None = None
    configured: tuple[str, ...] = ()
    skipped: tuple[str, ...] = ()
    permission_denied: tuple[str, ...] = ()
    failed: tuple[str, ...] = ()
    diagnostics: tuple[Diagnostic, ...] = ()
    omitted_defaults: int = 0
    secrets_count: int = 0
    secrets_handler: str = "redact"
    packages: PackageSummary | None = None
    duration: float = 0.0

    @property
    def errors(self) -> tuple[Diagnostic, ...]:
        return tuple(d for d in self.diagnostics if d.severity == Severity.ERROR)

    @property
    def warnings(self) -> tuple[Diagnostic, ...]:
        return tuple(d for d in self.diagnostics if d.severity == Severity.WARNING)

    @property
    def has_errors(self) -> bool:
        return bool(self.failed) or any(
            d.severity == Severity.ERROR for d in self.diagnostics
        )

    @property
    def has_warnings(self) -> bool:
        return bool(self.permission_denied) or any(
            d.severity == Severity.WARNING for d in self.diagnostics
        )


class ScanState:
    """Per-scan coordination state owned by ``NixScribe``.

    Holds typed resource claims, structured diagnostics, and read-only, frozen
    snapshots of modules and outcomes produced by earlier scanners in the run.
    """

    def __init__(
        self,
        *,
        claims: ClaimRegistry | None = None,
        diagnostics: Diagnostics | None = None,
        results: Mapping[str, NixModule | None] | Iterable[NixModule] | None = None,
    ) -> None:
        self.claims: ClaimRegistry = claims if claims is not None else ClaimRegistry()
        self.diagnostics: Diagnostics = (
            diagnostics if diagnostics is not None else Diagnostics()
        )
        self._records: dict[str, ScannerRecord] = {}
        self._results_cache: dict[str, NixModule | None] = {}
        if results is None:
            return
        if isinstance(results, Mapping):
            for name, mod in results.items():
                self.record_result(name, mod)
        else:
            for idx, mod in enumerate(results):
                base_key = mod.prefix or type(mod).__name__
                key = base_key if base_key not in self._records else f"{base_key}#{idx}"
                self.record_result(key, mod)

    @property
    def records(self) -> Mapping[str, ScannerRecord]:
        """Read-only view of scanner records recorded so far."""
        return MappingProxyType(self._records)

    @property
    def results(self) -> Mapping[str, NixModule | None]:
        """Read-only view of scanner modules recorded so far."""
        return MappingProxyType(self._results_cache)

    def record_result(
        self,
        scanner_name: str,
        result: NixModule | None,
        *,
        status: ScanStatus | None = None,
        error: str | None = None,
        denied_paths: Sequence[str] = (),
    ) -> None:
        """Freezes and records the outcome of a scanner for downstream phases."""
        if result is not None:
            result.freeze()
            resolved_status = status if status is not None else ScanStatus.CONFIGURED
        else:
            resolved_status = status if status is not None else ScanStatus.NOT_DETECTED

        self._records[scanner_name] = ScannerRecord(
            name=scanner_name,
            status=resolved_status,
            module=result,
            error=error,
            denied_paths=tuple(dict.fromkeys(denied_paths)),
        )
        self._results_cache[scanner_name] = result

    def by_status(self, *statuses: ScanStatus) -> list[str]:
        """Returns scanner names matching any of the given statuses in scan order."""
        target = set(statuses)
        return [name for name, rec in self._records.items() if rec.status in target]

    def get(self, module_type: type[M]) -> M | None:
        """Returns the first recorded result matching ``module_type``, or None."""
        for rec in self._records.values():
            if isinstance(rec.module, module_type):
                return rec.module
        return None

    def of_type(self, module_type: type[M]) -> tuple[M, ...]:
        """Returns all recorded results matching ``module_type`` in scan order."""
        return tuple(
            rec.module
            for rec in self._records.values()
            if isinstance(rec.module, module_type)
        )

    def has(self, module_type: type[NixModule]) -> bool:
        """Returns True if any recorded result matches ``module_type``."""
        return self.get(module_type) is not None
