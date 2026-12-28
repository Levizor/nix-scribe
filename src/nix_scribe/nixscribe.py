from __future__ import annotations

import logging
import os
import platform
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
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
from nix_scribe.lib.claims import ClaimRegistry
from nix_scribe.lib.context import ElevationRequest, SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.nix_module import NixModule
from nix_scribe.lib.packages.manager import PackageManager
from nix_scribe.lib.packages.resolver import PackageResolver
from nix_scribe.lib.registry import Scanner
from nix_scribe.lib.state import ScanState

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
        self.context = SystemContext(
            root_path,
            use_sudo=resolved_sudo,
            package_managers=package_managers,
            package_resolver=package_resolver,
        )
        # Order scanners by phase with deterministic tie-breaking by scanner name.
        self.scanners = dict(
            sorted(scanners.items(), key=lambda item: (item[1].phase, item[0]))
        )
        self.state: ScanState = ScanState(results=dict.fromkeys(self.scanners))
        self.config: SystemConfiguration | None = None
        self.defaults_mode: DefaultsMode = defaults_mode
        self.secrets_handler: SecretsHandler = (
            get_secrets_handler(secrets_handler)
            if isinstance(secrets_handler, str)
            else secrets_handler
        )
        self.stripped_defaults: list[OptionRecord] = []
        self.matched_secrets: list[OptionRecord] = []
        self._prompt_sudo = prompt_sudo

    @property
    def results(self) -> Mapping[str, NixModule | None]:
        return self.state.results

    @property
    def configured_scanners(self) -> list[str]:
        return [name for name, mod in self.state.results.items() if mod is not None]

    @property
    def skipped_scanners(self) -> list[str]:
        return [name for name, mod in self.state.results.items() if mod is None]

    def _collect_metadata(self) -> SystemMetadata:
        hostname: str | None = None
        if self.context.path_exists("/etc/hostname"):
            try:
                raw_hostname = self.context.read_file("/etc/hostname").strip()
                if raw_hostname:
                    hostname = raw_hostname
            except Exception:
                pass

        arch = platform.machine() or "x86_64"
        return SystemMetadata(
            hostname=hostname,
            system=f"{arch}-linux",
        )

    def _clear_empty_results(self, system_config: SystemConfiguration) -> None:
        """Mark scanners as skipped and drop their claims when filtering removes all output."""
        for scanner_name, result in list(self.state.results.items()):
            if result is not None and scanner_name not in system_config.sources:
                self.state.record_result(scanner_name, None)
                self.state.claims.remove_by(scanner_name)

    def scan(self, observer: ScanObserver | None = None) -> SystemConfiguration:
        """Runs all scheduled scanners and returns a deterministic SystemConfiguration."""
        logger.info("Starting nix-scribe system scan...")
        self.context.log_target_info()

        scan_start = time.perf_counter()
        self.state = ScanState(results=dict.fromkeys(self.scanners))
        self.stripped_defaults = []
        self.matched_secrets = []
        system_config = SystemConfiguration(metadata=self._collect_metadata())

        for scanner in self.scanners.values():
            if observer is not None:
                observer.on_scanner_start(scanner.name)
            self._run_scanner(scanner, system_config, observer=observer)
            if observer is not None:
                observer.on_scanner_done(scanner.name)

        system_config, matched_defaults = filter_defaults(
            system_config, mode=self.defaults_mode
        )
        if self.defaults_mode in (DefaultsMode.KEEP_ENABLE, DefaultsMode.STRIP):
            self.stripped_defaults = matched_defaults
            if matched_defaults:
                logger.info(
                    "Omitted %d option(s) matching NixOS defaults",
                    len(matched_defaults),
                )
                for rec in matched_defaults:
                    display_val = "<redacted>" if rec.secret else repr(rec.value)
                    logger.debug(
                        "Omitted default option: %s = %s", rec.key, display_val
                    )
            self._clear_empty_results(system_config)
        elif self.defaults_mode == DefaultsMode.COMMENT and matched_defaults:
            logger.info(
                "Annotated %d option(s) matching NixOS defaults",
                len(matched_defaults),
            )
            for rec in matched_defaults:
                display_val = "<redacted>" if rec.secret else repr(rec.value)
                logger.debug("Annotated default option: %s = %s", rec.key, display_val)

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
            self._clear_empty_results(system_config)

        total_scanners = len(self.scanners)
        scan_duration = time.perf_counter() - scan_start
        configured_count = len(self.configured_scanners)
        logger.info(
            "Finished system scan in %.2fs (%d scanned, %d configured, %d skipped)",
            scan_duration,
            total_scanners,
            configured_count,
            total_scanners - configured_count,
        )

        self.config = system_config
        return system_config

    def _run_scanner(
        self,
        scanner: Scanner,
        target: SystemConfiguration,
        observer: ScanObserver | None = None,
    ) -> None:
        """Runs a single scanner, merging emitted options and handling sudo requests."""
        while True:
            try:
                if not scanner.scan:
                    logger.warning(f"Scanner {scanner.name} has no scan function.")
                    self.state.record_result(scanner.name, None)
                    return

                providers: dict[type[Any], Any] = {
                    SystemContext: self.context,
                    ScanState: self.state,
                    ClaimRegistry: self.state.claims,
                }
                pos_args, kw_args = (
                    scanner.signature.bind(providers)
                    if scanner.signature is not None
                    else ([], {})
                )
                scan_data = scanner.scan(*pos_args, **kw_args)
                logger.debug(f"Scanned {scanner.name}")
                if isinstance(scan_data, NixModule):
                    mod_cfg = emit_config(
                        scan_data,
                        source=scanner.name,
                        prefix=scan_data.prefix,
                    )
                    if not mod_cfg:
                        self.state.record_result(scanner.name, None)
                        logger.debug(
                            f"Scanner {scanner.name} yielded no configured options; skipping."
                        )
                    else:
                        self.state.record_result(scanner.name, scan_data)
                        conflicts = target.merge(mod_cfg)
                        for conflict in conflicts:
                            rejected = (
                                "<redacted>"
                                if conflict.secret
                                else repr(conflict.rejected_value)
                            )
                            opt_path = (
                                ".".join(conflict.path)
                                if conflict.path
                                else "<unknown>"
                            )
                            logger.warning(
                                "Conflict on '%s' from '%s' (kept '%s'): rejected %s",
                                opt_path,
                                conflict.source,
                                conflict.winner or "<unknown>",
                                rejected,
                            )
                        typed_claims = scan_data.resolve_typed_claims()
                        if typed_claims:
                            self.state.claims.add(*typed_claims, by=scanner.name)
                else:
                    self.state.record_result(scanner.name, None)
                break
            except ElevationRequest as e:
                logger.warning(
                    f"Permission denied in scanner '{scanner.name}' while accessing '{e.target}'"
                )

                if self.context.use_sudo:
                    logger.error(
                        "Sudo was attempted, but failed (authentication or access failure). Skipping."
                    )
                    self.state.record_result(scanner.name, None)
                    return

                if observer is not None:
                    observer.on_pause()

                try:
                    retry_with_sudo = (
                        self._prompt_sudo(scanner.name, e.target)
                        if self._prompt_sudo is not None
                        else False
                    )
                    if retry_with_sudo:
                        if self.context.verify_sudo():
                            logger.info("Sudo privileges acquired!")
                            continue
                        logger.warning("Sudo authentication failed. Skipping.")
                        self.state.record_result(scanner.name, None)
                        return
                    logger.warning("Skipping this scanner.")
                    self.state.record_result(scanner.name, None)
                    return
                finally:
                    if observer is not None:
                        observer.on_resume()
            except Exception as e:
                logger.error(f"Failed scanning {scanner.name}: {e}")
                self.state.record_result(scanner.name, None)
                return
