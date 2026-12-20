from __future__ import annotations

import datetime
import logging
import os
import platform
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

from nix_scribe.export import (
    DefaultsMode,
    OptionRecord,
    SystemConfiguration,
    SystemMetadata,
    filter_defaults,
)
from nix_scribe.lib.claims import ClaimRegistry
from nix_scribe.lib.context import ElevationRequest, SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.nix_module import NixModule
from nix_scribe.lib.registry import Scanner
from nix_scribe.lib.scheduler import ScannerScheduler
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
        modules: dict[str, Scanner],
        *,
        root_path: Path = Path("/"),
        use_sudo: bool | None = None,
        prompt_sudo: Callable[[str, str], bool] | None = None,
        defaults_mode: DefaultsMode = DefaultsMode.KEEP_ENABLE,
    ) -> None:
        resolved_sudo = use_sudo if use_sudo is not None else (os.geteuid() == 0)
        self.context = SystemContext(root_path, use_sudo=resolved_sudo)
        self.modules = ScannerScheduler.schedule(modules)
        self.results: dict[str, NixModule | None] = dict.fromkeys(self.modules)
        self.state: ScanState = ScanState()
        self.config: SystemConfiguration | None = None
        self.defaults_mode: DefaultsMode = defaults_mode
        self.stripped_defaults: list[OptionRecord] = []
        self._prompt_sudo = prompt_sudo

    @property
    def configured_modules(self) -> list[str]:
        return [name for name, mod in self.results.items() if mod is not None]

    @property
    def skipped_modules(self) -> list[str]:
        return [name for name, mod in self.results.items() if mod is None]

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
            os_info=dict(self.context.os_info),
        )

    def scan(self, observer: ScanObserver | None = None) -> SystemConfiguration:
        """Runs all scheduled scanners and returns a deterministic SystemConfiguration."""
        logger.debug(datetime.datetime.now())
        logger.info("Starting nix-scribe system scan...")

        scan_start = time.perf_counter()
        self.results = dict.fromkeys(self.modules)
        self.state = ScanState()
        self.stripped_defaults = []
        system_config = SystemConfiguration(metadata=self._collect_metadata())

        for scanner in self.modules.values():
            if observer is not None:
                observer.on_scanner_start(scanner.name)
            self._scan_module(scanner, system_config, observer=observer)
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
                    logger.debug("Omitted default option: %s = %r", rec.key, rec.value)
            # Clear modules whose emitted options were all stripped and have no standalone assets
            for mod_name, mod_result in list(self.results.items()):
                if mod_result is not None and mod_name not in system_config.sources:
                    self.results[mod_name] = None
                    self.state.record_result(mod_name, None)
        elif self.defaults_mode == DefaultsMode.COMMENT and matched_defaults:
            logger.info(
                "Annotated %d option(s) matching NixOS defaults",
                len(matched_defaults),
            )
            for rec in matched_defaults:
                logger.debug("Annotated default option: %s = %r", rec.key, rec.value)

        total_modules = len(self.modules)
        scan_duration = time.perf_counter() - scan_start
        configured_count = len(self.configured_modules)
        logger.info(
            "Finished system scan in %.2fs (%d scanned, %d configured, %d skipped)",
            scan_duration,
            total_modules,
            configured_count,
            total_modules - configured_count,
        )

        self.config = system_config
        return system_config

    def _scan_module(
        self,
        mod: Scanner,
        target: SystemConfiguration,
        observer: ScanObserver | None = None,
    ) -> None:
        """Runs a single scanner, merging emitted options and handling sudo requests."""
        while True:
            try:
                if not mod.scan:
                    logger.warning(f"Module {mod.name} has no scanner.")
                    self.state.record_result(mod.name, None)
                    return

                providers: dict[type[Any], Any] = {
                    SystemContext: self.context,
                    ScanState: self.state,
                    ClaimRegistry: self.state.claims,
                }
                pos_args, kw_args = (
                    mod.signature.bind(providers)
                    if mod.signature is not None
                    else ([], {})
                )
                scan_data = mod.scan(*pos_args, **kw_args)
                logger.debug(f"Scanned {mod.name}")
                if isinstance(scan_data, NixModule):
                    mod_cfg = emit_config(
                        scan_data,
                        source=mod.name,
                        description=mod.description,
                        prefix=scan_data.prefix,
                    )
                    if not mod_cfg:
                        self.results[mod.name] = None
                        self.state.record_result(mod.name, None)
                        logger.debug(
                            f"Module {mod.name} yielded no configured options; skipping."
                        )
                    else:
                        self.results[mod.name] = scan_data
                        self.state.record_result(mod.name, scan_data)
                        conflicts = target.merge(mod_cfg)
                        for conflict in conflicts:
                            logger.warning(
                                f"Conflict from '{conflict.source}': rejected '{conflict.rejected_value}'"
                            )
                        pkg_claims = scan_data.resolve_package_claims()
                        if pkg_claims:
                            self.context.packages.claim(*pkg_claims, by=mod.name)
                        res_claims = scan_data.resolve_resource_claims()
                        if res_claims:
                            self.state.claims.add(*res_claims, by=mod.name)
                else:
                    self.results[mod.name] = None
                    self.state.record_result(mod.name, None)
                break
            except ElevationRequest as e:
                logger.warning(
                    f"Permission denied in scanner '{mod.name}' while accessing '{e.target}'"
                )

                if self.context.use_sudo:
                    logger.error(
                        "Sudo was attempted, but failed (authentication or access failure). Skipping."
                    )
                    self.state.record_result(mod.name, None)
                    return

                if observer is not None:
                    observer.on_pause()

                try:
                    retry_with_sudo = (
                        self._prompt_sudo(mod.name, e.target)
                        if self._prompt_sudo is not None
                        else False
                    )
                    if retry_with_sudo:
                        if self.context.verify_sudo():
                            logger.info("Sudo privileges acquired!")
                            continue
                        logger.warning("Sudo authentication failed. Skipping.")
                        self.state.record_result(mod.name, None)
                        return
                    logger.warning("Skipping this scanner.")
                    self.state.record_result(mod.name, None)
                    return
                finally:
                    if observer is not None:
                        observer.on_resume()
            except Exception as e:
                logger.error(f"Failed scanning {mod.name}: {e}")
                self.state.record_result(mod.name, None)
                return
