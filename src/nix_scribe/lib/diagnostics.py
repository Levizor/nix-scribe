"""Structured user-facing scan diagnostics."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from enum import StrEnum


class Severity(StrEnum):
    """Severity level for a scan diagnostic."""

    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class Diagnostic:
    """A single structured finding emitted during a scan run."""

    severity: Severity
    code: str
    message: str
    source: str = "nix-scribe"
    path: str | None = None
    hint: str | None = None


class Diagnostics:
    """Per-run collector of structured diagnostics, with optional source scoping."""

    def __init__(
        self,
        *,
        _store: list[Diagnostic] | None = None,
        _default_source: str = "nix-scribe",
    ) -> None:
        self._items: list[Diagnostic] = _store if _store is not None else []
        self._default_source = _default_source

    def for_source(self, source: str) -> Diagnostics:
        """Returns a lightweight view writing into this collector with a default source."""
        return Diagnostics(_store=self._items, _default_source=source)

    def emit(
        self,
        severity: Severity,
        code: str,
        message: str,
        *,
        source: str | None = None,
        path: str | None = None,
        hint: str | None = None,
    ) -> Diagnostic:
        """Creates, records, and returns a Diagnostic."""
        diag = Diagnostic(
            severity=severity,
            code=code,
            message=message,
            source=self._default_source if source is None else source,
            path=path,
            hint=hint,
        )
        self._items.append(diag)
        return diag

    def info(self, code: str, message: str, **kwargs: str | None) -> Diagnostic:
        """Records an informational diagnostic."""
        return self.emit(Severity.INFO, code, message, **kwargs)

    def warn(self, code: str, message: str, **kwargs: str | None) -> Diagnostic:
        """Records a warning diagnostic."""
        return self.emit(Severity.WARNING, code, message, **kwargs)

    def error(self, code: str, message: str, **kwargs: str | None) -> Diagnostic:
        """Records an error diagnostic."""
        return self.emit(Severity.ERROR, code, message, **kwargs)

    def _of_severity(self, severity: Severity) -> tuple[Diagnostic, ...]:
        return tuple(d for d in self._items if d.severity == severity)

    @property
    def items(self) -> tuple[Diagnostic, ...]:
        """Snapshot of all recorded diagnostics in emission order."""
        return tuple(self._items)

    @property
    def warnings(self) -> tuple[Diagnostic, ...]:
        return self._of_severity(Severity.WARNING)

    @property
    def errors(self) -> tuple[Diagnostic, ...]:
        return self._of_severity(Severity.ERROR)

    @property
    def has_warnings(self) -> bool:
        return any(d.severity == Severity.WARNING for d in self._items)

    @property
    def has_errors(self) -> bool:
        return any(d.severity == Severity.ERROR for d in self._items)

    def __len__(self) -> int:
        return len(self._items)

    def __bool__(self) -> bool:
        return bool(self._items)

    def __iter__(self) -> Iterator[Diagnostic]:
        return iter(self._items)
