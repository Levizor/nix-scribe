from __future__ import annotations

import fnmatch
import sys
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, fields
from enum import IntEnum
from typing import Any, Literal, TypeVar

from nix_scribe.lib.claims import ClaimRegistry, PortClaim
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.di import ScannerSignature, analyze_signature
from nix_scribe.lib.diagnostics import Diagnostics
from nix_scribe.lib.firewall import apply_open_firewall
from nix_scribe.lib.nix_module import NixModule
from nix_scribe.lib.state import ScanState

FuncT = TypeVar("FuncT", bound=Callable[..., Any])


@dataclass(frozen=True)
class ScannerFilter:
    """Immutable value object holding parsed scanner filter rules."""

    enable: tuple[str, ...] = ()
    disable: tuple[str, ...] = ()
    only: tuple[str, ...] = ()

    @classmethod
    def from_raw(
        cls,
        enable: list[str] | None = None,
        disable: list[str] | None = None,
        only: list[str] | None = None,
    ) -> ScannerFilter:
        """Parses raw CLI pattern inputs ONCE into clean immutable tuples."""
        return cls(
            enable=tuple(cls._parse(enable)),
            disable=tuple(cls._parse(disable)),
            only=tuple(cls._parse(only)),
        )

    @staticmethod
    def _parse(patterns: list[str] | None) -> list[str]:
        if not patterns:
            return []
        return [
            item.strip()
            for entry in patterns
            for item in entry.split(",")
            if item.strip()
        ]

    def matches(self, name: str, patterns: Sequence[str]) -> bool:
        """Returns True if scanner name matches any pattern in patterns."""
        return any(
            fnmatch.fnmatch(name, pat) or fnmatch.fnmatch(name, f"{pat}.*")
            for pat in patterns
        )

    def is_active(self, name: str, is_default_blacklisted: bool) -> bool:
        """Determines if a scanner is active under this filter spec."""
        if self.only and not self.matches(name, self.only):
            return False

        is_cli_enabled = bool(self.enable and self.matches(name, self.enable))
        is_cli_disabled = bool(self.disable and self.matches(name, self.disable))

        if (is_cli_disabled or is_default_blacklisted) and not is_cli_enabled:
            return False

        return True

    def get_status(self, name: str, is_default_blacklisted: bool) -> str:
        """Computes the status label for a scanner under this filter spec."""
        if self.is_active(name, is_default_blacklisted):
            if is_default_blacklisted and self.matches(name, self.enable):
                return "[green]enabled (via CLI)[/green]"
            return "[green]enabled[/green]"
        else:
            if self.disable and self.matches(name, self.disable):
                return "[yellow]disabled (via CLI)[/yellow]"
            if self.only and not self.matches(name, self.only):
                return "[dim]excluded (--only)[/dim]"
            if is_default_blacklisted:
                return "[yellow]disabled (default)[/yellow]"
            return "[yellow]disabled[/yellow]"

    def validate_patterns(self, scanners: dict[str, Scanner]) -> None:
        """Validates that every user-supplied pattern matches at least one scanner."""
        options = (
            (self.enable, "--enable-scanner (-e)"),
            (self.disable, "--disable-scanner (-d)"),
            (self.only, "--only"),
        )
        for patterns, option_name in options:
            for pattern in patterns:
                if not any(self.matches(name, [pattern]) for name in scanners):
                    raise InvalidScannerError(
                        f"Scanner pattern '{pattern}' specified in {option_name} did not match any available scanner."
                    )

    def filter(self, scanners: dict[str, Scanner]) -> dict[str, Scanner]:
        """Filters scanners using default_enabled plus --only, -e, and -d rules."""
        self.validate_patterns(scanners)
        return {
            name: scanner
            for name, scanner in scanners.items()
            if self.is_active(name, not scanner.default_enabled)
        }


class ScannerPhase(IntEnum):
    NORMAL = 50
    LATE = 100


DEFAULT_PARAM_TYPES: dict[str, type[Any]] = {
    "context": SystemContext,
    "ctx": SystemContext,
    "state": ScanState,
    "claims": ClaimRegistry,
    "diagnostics": Diagnostics,
}

_ACTIVE_CAPTURE: ContextVar[list[Scanner] | None] = ContextVar(
    "_nix_scribe_active_scanner_capture", default=None
)


@contextmanager
def capture_created_scanners() -> Iterator[list[Scanner]]:
    """Collect Scanner instances constructed within the active execution context."""
    captured: list[Scanner] = []
    token = _ACTIVE_CAPTURE.set(captured)
    try:
        yield captured
    finally:
        _ACTIVE_CAPTURE.reset(token)


class Scanner:
    def __init__(
        self,
        name: str,
        phase: ScannerPhase = ScannerPhase.NORMAL,
        default_enabled: bool = True,
    ) -> None:
        self.name = name
        self.phase = phase
        self.default_enabled = default_enabled
        self._scan: Callable[..., Any] | None = None
        self._signature: ScannerSignature | None = None
        # Track the defining module so ScannerLoader can distinguish owned scanners from re-exports.
        self.owner_module: str | None = sys._getframe(1).f_globals.get("__name__")
        captured = _ACTIVE_CAPTURE.get()
        if captured is not None:
            captured.append(self)

    @property
    def scan(self) -> Callable[..., Any] | None:
        return self._scan

    @scan.setter
    def scan(self, func: Callable[..., Any] | None) -> None:
        self._scan = func
        self._signature = (
            analyze_signature(func, name_fallbacks=DEFAULT_PARAM_TYPES)
            if func is not None
            else None
        )

    @property
    def signature(self) -> ScannerSignature | None:
        """Pre-analyzed DI signature for the registered scanner callable."""
        return self._signature

    def scanner(self) -> Callable[[FuncT], FuncT]:
        """Decorator to register the scanner function."""

        def decorator(func: FuncT) -> FuncT:
            self.scan = func
            return func

        return decorator


class InvalidScannerError(ValueError):
    """Raised when a user-specified scanner pattern does not match any available scanner."""


def presence_scanner(
    name: str,
    contract: type[NixModule],
    *,
    phase: ScannerPhase = ScannerPhase.NORMAL,
    default_enabled: bool = True,
    binaries: Sequence[str] = (),
    units: Sequence[str] = (),
    unit_mode: Literal["enabled", "exists"] = "enabled",
    user_units: Sequence[str] = (),
    files: Sequence[str] = (),
    dirs: Sequence[str] = (),
    conflict_units: Sequence[str] = (),
    mask_units: Sequence[str] = (),
    mask_user_units: Sequence[str] = (),
    open_firewall_ports: Sequence[PortClaim] = (),
    open_firewall_attr: str = "openFirewall",
) -> Scanner:
    """Builds a Scanner that emits ``contract(enable=True)`` when any marker is present.

    Returns ``None`` if any unit in ``mask_units`` / ``mask_user_units`` is masked or
    any unit in ``conflict_units`` is enabled. When ``open_firewall_ports`` is set,
    reconciles ``open_firewall_attr`` against ``context.firewall``.
    """
    if open_firewall_ports:
        contract_fields = {f.name for f in fields(contract)}
        if open_firewall_attr not in contract_fields:
            raise ValueError(
                f"{contract.__name__} has no declared option field {open_firewall_attr!r}"
            )

    sc = Scanner(name, phase=phase, default_enabled=default_enabled)
    # Credit the caller module (not lib.scanner) so ScannerLoader recognizes ownership.
    sc.owner_module = sys._getframe(1).f_globals.get("__name__")

    @sc.scanner()
    def scan(
        context: SystemContext,
        diagnostics: Diagnostics | None = None,
    ) -> NixModule | None:
        if any(context.systemctl.is_masked(u) for u in mask_units):
            return None
        if any(context.user_systemctl.is_masked(u) for u in mask_user_units):
            return None
        if any(context.systemctl.is_enabled(u) for u in conflict_units):
            return None

        unit_check = (
            context.systemctl.exists
            if unit_mode == "exists"
            else context.systemctl.is_enabled
        )
        matched = (
            any(context.find_executable_path(b) is not None for b in binaries)
            or any(unit_check(u) for u in units)
            or any(context.user_systemctl.exists(u) for u in user_units)
            or any(context.is_file(p) for p in files)
            or any(context.is_dir(p) for p in dirs)
        )
        if not matched:
            return None
        mod = contract(enable=True)
        if open_firewall_ports:
            apply_open_firewall(
                mod,
                context,
                open_firewall_ports,
                attr=open_firewall_attr,
                diagnostics=diagnostics,
            )
        return mod

    return sc
