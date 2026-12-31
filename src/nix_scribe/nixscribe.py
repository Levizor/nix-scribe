from __future__ import annotations

import logging
import os
import platform
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from types import MappingProxyType
from typing import Any, Protocol

from nix_scribe.export import (
    DefaultsMode,
    OptionRecord,
    SecretsHandler,
    SystemConfiguration,
    SystemMetadata,
    filter_defaults,
    get_secrets_handler,
)
from nix_scribe.lib.claims import ClaimRegistry, PackageClaim
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.diagnostics import Diagnostics
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.nix_module import NixModule
from nix_scribe.lib.packages.manager import PackageManager
from nix_scribe.lib.packages.resolver import PackageResolver
from nix_scribe.lib.scanner import Scanner
from nix_scribe.lib.state import (
    PackageSummary,
    ScannerRecord,
    ScanState,
    ScanStatus,
    ScanSummary,
)

logger = logging.getLogger(__name__)


class ScanObserver(Protocol):
    """Lifecycle hooks for UI progress reporting during system scans."""

    def on_scanner_start(self, scanner_name: str) -> None: ...

    def on_scanner_done(self, scanner_name: str) -> None: ...

    def on_pause(self) -> None: ...

    def on_resume(self) -> None: ...


class NixScribe:
    """Orchestrates host scanning into a deterministic SystemConfiguration."""

    def __init__(
        self,
        scanners: dict[str, Scanner],
        *,
        root_path: Path = Path("/"),
        use_sudo: bool | None = None,
        prompt_sudo: Callable[[str, str], bool] | None = None,
        defaults_mode: DefaultsMode = DefaultsMode.KEEP_ENABLE,
        secrets_handler: SecretsHandler | str = "redact",
        package_managers: Sequence[type[PackageManager]] | None = None,
        package_resolver: PackageResolver | None = None,
    ) -> None:
        resolved_sudo = use_sudo if use_sudo is not None else (os.geteuid() == 0)
        self._prompt_sudo = prompt_sudo
        self._active_scanner: str | None = None
        self._active_observer: ScanObserver | None = None
        self.context = SystemContext(
            root_path,
            use_sudo=resolved_sudo,
            request_elevation=(
                self._handle_elevation_request if prompt_sudo is not None else None
            ),
            package_managers=package_managers,
            package_resolver=package_resolver,
        )
        # Order scanners by phase with deterministic tie-breaking by scanner name.
        self.scanners = dict(
            sorted(scanners.items(), key=lambda item: (item[1].phase, item[0]))
        )
        self.state: ScanState = ScanState(results=dict.fromkeys(self.scanners))
        self.config: SystemConfiguration | None = None
        self.summary: ScanSummary | None = None
        self.defaults_mode: DefaultsMode = defaults_mode
        self.secrets_handler: SecretsHandler = (
            get_secrets_handler(secrets_handler)
            if isinstance(secrets_handler, str)
            else secrets_handler
        )
        self.stripped_defaults: list[OptionRecord] = []
        self.matched_secrets: list[OptionRecord] = []
        self._last_duration: float = 0.0

    @property
    def results(self) -> Mapping[str, NixModule | None]:
        return self.state.results

    @property
    def records(self) -> Mapping[str, ScannerRecord]:
        return self.state.records

    @property
    def diagnostics(self) -> Diagnostics:
        return self.state.diagnostics

    @property
    def configured_scanners(self) -> list[str]:
        return self.state.by_status(ScanStatus.CONFIGURED)

    @property
    def skipped_scanners(self) -> list[str]:
        return self.state.by_status(
            ScanStatus.NOT_DETECTED,
            ScanStatus.ALL_DEFAULTS,
            ScanStatus.SECRETS_STRIPPED,
        )

    @property
    def permission_denied_scanners(self) -> list[str]:
        return self.state.by_status(ScanStatus.PERMISSION_DENIED)

    @property
    def failed_scanners(self) -> list[str]:
        return self.state.by_status(ScanStatus.FAILED)

    def build_summary(self, *, duration: float | None = None) -> ScanSummary:
        """Builds an immutable ScanSummary snapshot for reporting and UI rendering."""
        with self.context.suppress_permission_denials():
            os_info = MappingProxyType(dict(self.context.os_info))
            package_managers = tuple(pm.name for pm in self.context.package_managers)

        pkgs = self.context.cached_packages
        pkg_summary: PackageSummary | None = None
        if pkgs is not None and (pkgs.resolved or pkgs.unmapped):
            explicit = sum(1 for p in pkgs.resolved if p.is_explicit)
            preinstalled = sum(1 for p in pkgs.resolved if p.is_preinstalled)
            claimed = sum(
                1
                for c in self.state.claims.of_type(PackageClaim)
                if pkgs.has(c.attribute)
            )
            pkg_summary = PackageSummary(
                resolved=len(pkgs.resolved),
                explicit=explicit,
                preinstalled=preinstalled,
                claimed=claimed,
                unmapped=len(pkgs.unmapped),
            )

        summary = ScanSummary(
            root=self.context.root,
            os_info=os_info,
            package_managers=package_managers,
            configured=tuple(self.configured_scanners),
            skipped=tuple(self.skipped_scanners),
            permission_denied=tuple(self.permission_denied_scanners),
            failed=tuple(self.failed_scanners),
            diagnostics=self.state.diagnostics.items,
            omitted_defaults=len(self.stripped_defaults),
            secrets_count=len(self.matched_secrets),
            secrets_handler=self.secrets_handler.name,
            packages=pkg_summary,
            duration=self._last_duration if duration is None else duration,
        )
        self.summary = summary
        return summary

    def _handle_elevation_request(self, path: str) -> bool:
        if self._prompt_sudo is None:
            return False

        scanner_name = self._active_scanner or "nix-scribe"
        logger.warning(
            "Permission denied in scanner '%s' while accessing '%s'",
            scanner_name,
            path,
        )

        observer = self._active_observer
        if observer is not None:
            observer.on_pause()

        try:
            if not self._prompt_sudo(scanner_name, path):
                logger.warning("Sudo elevation declined.")
                return False
            if self.context.verify_sudo():
                logger.info("Sudo privileges acquired!")
                return True
            logger.warning("Sudo authentication failed.")
            return False
        finally:
            if observer is not None:
                observer.on_resume()

    def _collect_metadata(self) -> SystemMetadata:
        hostname: str | None = None
        raw_hostname = self.context.read_optional_file("/etc/hostname")
        if raw_hostname is not None and (stripped := raw_hostname.strip()):
            hostname = stripped

        arch = platform.machine() or "x86_64"
        return SystemMetadata(
            hostname=hostname,
            system=f"{arch}-linux",
        )

    @staticmethod
    def _emit_denials(paths: Sequence[str], diagnostics: Diagnostics) -> None:
        for path in paths:
            diagnostics.warn(
                "permission.denied",
                f"Permission denied accessing {path}",
                path=path,
            )

    def _clear_empty_results(
        self,
        system_config: SystemConfiguration,
        *,
        affected_sources: set[str],
        empty_status: ScanStatus,
    ) -> None:
        """Marks previously configured scanners when post-scan filtering removed all options."""
        for scanner_name in affected_sources:
            rec = self.state.records.get(scanner_name)
            if (
                rec is not None
                and rec.status == ScanStatus.CONFIGURED
                and scanner_name not in system_config.sources
            ):
                resolved_status = (
                    ScanStatus.PERMISSION_DENIED if rec.denied_paths else empty_status
                )
                self.state.record_result(
                    scanner_name,
                    None,
                    status=resolved_status,
                    denied_paths=rec.denied_paths,
                )

    def scan(self, observer: ScanObserver | None = None) -> SystemConfiguration:
        """Runs all scheduled scanners and returns a deterministic SystemConfiguration."""
        logger.info("Starting nix-scribe system scan...")

        scan_start = time.perf_counter()
        self.state = ScanState(results=dict.fromkeys(self.scanners))
        self.stripped_defaults = []
        self.matched_secrets = []
        self._active_observer = observer

        try:
            with self.context.capture_permission_denials() as pre_denied:
                self.context.log_target_info()
                metadata = self._collect_metadata()
            self._emit_denials(pre_denied, self.state.diagnostics)

            system_config = SystemConfiguration(metadata=metadata)

            for scanner in self.scanners.values():
                if observer is not None:
                    observer.on_scanner_start(scanner.name)
                self._run_scanner(scanner, system_config)
                if observer is not None:
                    observer.on_scanner_done(scanner.name)
        finally:
            self._active_scanner = None
            self._active_observer = None

        system_config, matched_defaults = filter_defaults(
            system_config, mode=self.defaults_mode
        )
        if matched_defaults and self.defaults_mode in (
            DefaultsMode.KEEP_ENABLE,
            DefaultsMode.STRIP,
            DefaultsMode.COMMENT,
        ):
            verb = (
                "Annotated" if self.defaults_mode == DefaultsMode.COMMENT else "Omitted"
            )
            logger.info(
                "%s %d option(s) matching NixOS defaults", verb, len(matched_defaults)
            )
            for rec in matched_defaults:
                display_val = "<redacted>" if rec.secret else repr(rec.value)
                logger.debug("%s default option: %s = %s", verb, rec.key, display_val)
            if self.defaults_mode != DefaultsMode.COMMENT:
                self.stripped_defaults = matched_defaults
                self._clear_empty_results(
                    system_config,
                    affected_sources={
                        rec.source for rec in matched_defaults if rec.source
                    },
                    empty_status=ScanStatus.ALL_DEFAULTS,
                )

        system_config, matched_secrets = self.secrets_handler.handle(system_config)
        self.matched_secrets = matched_secrets
        if matched_secrets:
            handler_name = self.secrets_handler.name
            if handler_name == "include":
                logger.warning(
                    "Included %d secret(s) in generated configuration; do not commit publicly",
                    len(matched_secrets),
                )
            else:
                logger.info(
                    "Handled %d secret(s) using '%s' handler",
                    len(matched_secrets),
                    handler_name,
                )
            for rec in matched_secrets:
                logger.debug("Handled secret (%s): %s", handler_name, rec.key)
            self._clear_empty_results(
                system_config,
                affected_sources={rec.source for rec in matched_secrets if rec.source},
                empty_status=ScanStatus.SECRETS_STRIPPED,
            )

        scan_duration = time.perf_counter() - scan_start
        logger.info(
            "Finished system scan in %.2fs (%d scanned, %d configured, %d skipped, %d permission denied, %d failed)",
            scan_duration,
            len(self.scanners),
            len(self.configured_scanners),
            len(self.skipped_scanners),
            len(self.permission_denied_scanners),
            len(self.failed_scanners),
        )

        self._last_duration = scan_duration
        self.config = system_config
        self.summary = self.build_summary(duration=scan_duration)
        return system_config

    def _run_scanner(
        self,
        scanner: Scanner,
        target: SystemConfiguration,
    ) -> None:
        """Runs a single scanner, recording its outcome, claims, and diagnostics."""
        self._active_scanner = scanner.name
        scoped_diagnostics = self.state.diagnostics.for_source(scanner.name)

        try:
            if not scanner.scan:
                logger.warning("Scanner %s has no scan function.", scanner.name)
                self.state.record_result(
                    scanner.name, None, status=ScanStatus.NOT_DETECTED
                )
                return

            with self.context.capture_permission_denials() as denied_paths:
                try:
                    providers: dict[type[Any], Any] = {
                        SystemContext: self.context,
                        ScanState: self.state,
                        ClaimRegistry: self.state.claims,
                        Diagnostics: scoped_diagnostics,
                    }
                    pos_args, kw_args = (
                        scanner.signature.bind(providers)
                        if scanner.signature is not None
                        else ([], {})
                    )
                    scan_data = scanner.scan(*pos_args, **kw_args)
                    logger.debug("Scanned %s", scanner.name)

                    mod_cfg = (
                        emit_config(
                            scan_data, source=scanner.name, prefix=scan_data.prefix
                        )
                        if isinstance(scan_data, NixModule)
                        else None
                    )
                    if not mod_cfg:
                        status = (
                            ScanStatus.PERMISSION_DENIED
                            if denied_paths
                            else ScanStatus.NOT_DETECTED
                        )
                        self.state.record_result(
                            scanner.name,
                            None,
                            status=status,
                            denied_paths=denied_paths,
                        )
                        return

                    self.state.record_result(
                        scanner.name,
                        scan_data,
                        status=ScanStatus.CONFIGURED,
                        denied_paths=denied_paths,
                    )
                    for conflict in target.merge(mod_cfg):
                        rejected = (
                            "<redacted>"
                            if conflict.secret
                            else repr(conflict.rejected_value)
                        )
                        opt_path = (
                            ".".join(conflict.path) if conflict.path else "<unknown>"
                        )
                        winner = conflict.winner or "<unknown>"
                        logger.warning(
                            "Conflict on '%s' from '%s' (kept '%s'): rejected %s",
                            opt_path,
                            conflict.source,
                            winner,
                            rejected,
                        )
                        scoped_diagnostics.warn(
                            "config.conflict",
                            f"Option '{opt_path}' conflicted with '{winner}' (rejected {rejected})",
                        )
                    if typed_claims := scan_data.resolve_typed_claims():
                        self.state.claims.add(*typed_claims, by=scanner.name)
                except Exception as e:
                    logger.error("Failed scanning %s: %s", scanner.name, e)
                    scoped_diagnostics.error("scanner.failed", str(e))
                    self.state.record_result(
                        scanner.name,
                        None,
                        status=ScanStatus.FAILED,
                        error=str(e),
                        denied_paths=denied_paths,
                    )
                finally:
                    self._emit_denials(denied_paths, scoped_diagnostics)
        finally:
            self._active_scanner = None
