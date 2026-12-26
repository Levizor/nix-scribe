"""Pluggable post-scan secret handling pipeline and registry.

Mirrors ``export/exporter.py``: handlers inspect ``OptionRecord.secret``
(declared via ``option(secret=True)``) and transform ``SystemConfiguration``
before export (redact, strip, include, or external plugins such as sops-nix).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Protocol, runtime_checkable

from nix_scribe.export.expr import collect_expr_assets
from nix_scribe.export.ir import (
    UNSET,
    AssetRecord,
    OptionRecord,
    SystemConfiguration,
)

REDACTED_COMMENT = "re-run with --secrets include to include, or manage externally"


class UnknownSecretsHandlerError(ValueError):
    """Raised when requesting a secrets handler that is not registered."""


@runtime_checkable
class SecretsHandler(Protocol):
    """Protocol implemented by post-scan secret handling backends."""

    name: str
    description: str

    def handle(
        self, config: SystemConfiguration
    ) -> tuple[SystemConfiguration, list[OptionRecord]]: ...


def _secret_records(config: SystemConfiguration) -> list[OptionRecord]:
    return [record for record in config.options.values() if record.secret]


def _filter_secret_assets(
    config: SystemConfiguration,
    kept_records: list[OptionRecord],
    matched: list[OptionRecord],
) -> list[AssetRecord]:
    """Drops assets exclusively referenced by redacted or stripped secret records."""
    secret_assets = {
        asset for rec in matched for asset in collect_expr_assets(rec.value)
    }
    if not secret_assets:
        return config.assets
    kept_assets = {
        asset
        for rec in kept_records
        if not rec.redacted
        for asset in collect_expr_assets(rec.value)
    }
    dropped = secret_assets - kept_assets
    if not dropped:
        return config.assets
    return [ar for ar in config.assets if ar.asset not in dropped]


class RedactSecretsHandler:
    """Replaces secret options with redacted placeholders and comments."""

    name = "redact"
    description = "Comment out secret options with a redacted placeholder"

    def handle(
        self, config: SystemConfiguration
    ) -> tuple[SystemConfiguration, list[OptionRecord]]:
        matched = _secret_records(config)
        if not matched:
            return config, []

        kept_records: list[OptionRecord] = []
        for record in config.options.values():
            if not record.secret:
                kept_records.append(record)
                continue
            # Wipe value, conflicts, and arguments so secrets cannot leak via logs or unused args.
            kept_records.append(
                OptionRecord(
                    path=record.path,
                    value=None,
                    comment=REDACTED_COMMENT,
                    arguments=frozenset(),
                    source=record.source,
                    conflicts=(),
                    nix_default=UNSET,
                    secret=True,
                    redacted=True,
                )
            )
        assets = _filter_secret_assets(config, kept_records, matched)
        return config._subset_from_records(kept_records, assets), matched


class StripSecretsHandler:
    """Omits secret options from generated configuration."""

    name = "strip"
    description = "Omit secret options from generated configuration"

    def handle(
        self, config: SystemConfiguration
    ) -> tuple[SystemConfiguration, list[OptionRecord]]:
        matched = _secret_records(config)
        if not matched:
            return config, []

        kept_records = [r for r in config.options.values() if not r.secret]
        assets = _filter_secret_assets(config, kept_records, matched)
        return config._subset_from_records(kept_records, assets), matched


class IncludeSecretsHandler:
    """Preserves raw secret option values with scanner warning comments."""

    name = "include"
    description = "Include raw secret option values in generated configuration"

    def handle(
        self, config: SystemConfiguration
    ) -> tuple[SystemConfiguration, list[OptionRecord]]:
        return config, _secret_records(config)


class SecretsHandlerRegistry:
    """Registry mapping handler names to SecretsHandler instances."""

    def __init__(self, handlers: Iterable[SecretsHandler] = ()) -> None:
        self._handlers: dict[str, SecretsHandler] = {}
        for handler in handlers:
            self.register(handler)

    def register(self, handler: SecretsHandler) -> None:
        self._handlers[handler.name] = handler

    def unregister(self, name: str) -> None:
        self._handlers.pop(name, None)

    def get(self, name: str) -> SecretsHandler:
        if name not in self._handlers:
            available = ", ".join(sorted(self._handlers)) or "<none>"
            raise UnknownSecretsHandlerError(
                f"Unknown secrets handler '{name}'. Available handlers: {available}"
            )
        return self._handlers[name]

    def names(self) -> list[str]:
        return sorted(self._handlers)

    def all(self) -> list[SecretsHandler]:
        return [self._handlers[name] for name in self.names()]

    def __contains__(self, name: object) -> bool:
        return name in self._handlers


SECRETS_HANDLER_REGISTRY = SecretsHandlerRegistry()


def register_secrets_handler(handler: SecretsHandler) -> SecretsHandler:
    """Registers a secrets handler on the default global SecretsHandlerRegistry."""
    SECRETS_HANDLER_REGISTRY.register(handler)
    return handler


def unregister_secrets_handler(name: str) -> None:
    """Removes a secrets handler by name from the default global registry."""
    SECRETS_HANDLER_REGISTRY.unregister(name)


def get_secrets_handler(name: str) -> SecretsHandler:
    """Retrieves a secrets handler by name from the default global registry."""
    return SECRETS_HANDLER_REGISTRY.get(name)


def list_secrets_handlers() -> list[SecretsHandler]:
    """Lists all secrets handlers registered on the default global registry."""
    return SECRETS_HANDLER_REGISTRY.all()


def apply_secrets_handler(
    config: SystemConfiguration,
    handler: SecretsHandler | str = "redact",
) -> tuple[SystemConfiguration, list[OptionRecord]]:
    """Applies a SecretsHandler instance or registered handler name to config."""
    resolved = get_secrets_handler(handler) if isinstance(handler, str) else handler
    return resolved.handle(config)
