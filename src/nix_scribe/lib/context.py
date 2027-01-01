"""Best-effort scanner filesystem context and cached target-system queries.

``SystemContext`` layers scanner ergonomics on top of strict ``TargetFS``:
ordinary scanner reads never raise ``PermissionError`` (they notify passive
``on_permission_denied`` telemetry and return ``False`` / ``None`` / ``[]`` so
scanners can still emit partial configs alongside warnings). Subsystems that
need exact denial handling without polluting scanner telemetry use
``context.strict``, which shares the same sudo elevation state.
"""

from __future__ import annotations

import logging
import os
import platform
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, TypeVar

from nix_scribe.lib.packages import (
    DiscoveredPackage,
    PackageManager,
    PackageResolver,
    PackageState,
)
from nix_scribe.lib.parsers.kv import parse_kv
from nix_scribe.lib.systemctl import USER_UNIT_PATHS, Systemctl
from nix_scribe.lib.target_fs import (
    COMMON_TARGET_BINARIES_PATHS,
    LIB_DIR_64_SPLIT,
    LIB_DIR_GENERIC,
    LIB_DIRS_32_BASE,
    LIB_DIRS_64_BASE,
    MAX_SYMLINK_DEPTH,
    MULTIARCH_LIB_DIRS,
    TargetFS,
    _CommandError,
    _SudoState,
    lib_dirs,
    verify_sudo,
)

if TYPE_CHECKING:
    from nix_scribe.lib.firewall import HostFirewallPolicy

logger = logging.getLogger(__name__)

T = TypeVar("T")

__all__ = [
    "COMMON_TARGET_BINARIES_PATHS",
    "LIB_DIR_64_SPLIT",
    "LIB_DIR_GENERIC",
    "LIB_DIRS_32_BASE",
    "LIB_DIRS_64_BASE",
    "MAX_SYMLINK_DEPTH",
    "MULTIARCH_LIB_DIRS",
    "SystemContext",
    "SystemSnapshot",
    "TargetFS",
    "_CommandError",
    "format_os_display",
    "lib_dirs",
    "verify_sudo",
]


@dataclass(frozen=True)
class SystemSnapshot:
    """Zero-I/O immutable snapshot of system facts already cached on a SystemContext."""

    os_info: Mapping[str, str]
    package_managers: tuple[str, ...] | None = None
    packages: PackageState | None = None
    shared_denied_paths: tuple[str, ...] = ()


def format_os_display(os_info: dict[str, str], arch: str | None = None) -> str:
    """Formats os-release metadata and architecture into a single display string."""
    resolved_arch = arch or platform.machine()
    pretty_name = os_info.get("PRETTY_NAME") or os_info.get("NAME")
    version = os_info.get("VERSION_ID") or os_info.get("VERSION")
    if not pretty_name:
        return resolved_arch
    version_str = f" {version}" if version and version not in pretty_name else ""
    return f"{pretty_name}{version_str} ({resolved_arch})"


class SystemContext(TargetFS):
    """Best-effort filesystem facade with cached system facts for scanners.

    Overrides ``TargetFS`` read/probe primitives to catch ``PermissionError``
    after ``TargetFS`` has already tried (or declined) sudo, notify passive
    ``on_permission_denied`` telemetry, and return ``False`` / ``None`` / ``[]``.
    Callers that need to distinguish missing paths from permission denials or
    avoid attributing denials to the active scanner should use ``context.strict``
    (a ``TargetFS`` view sharing the same ``_SudoState``).
    """

    def __init__(
        self,
        root: Path,
        use_sudo: bool = False,
        *,
        on_sudo_needed: Callable[[str], bool] | None = None,
        on_permission_denied: Callable[[str], None] | None = None,
        package_managers: Sequence[type[PackageManager]] | None = None,
        package_resolver: PackageResolver | None = None,
        _sudo_state: _SudoState | None = None,
    ):
        super().__init__(
            root,
            use_sudo=use_sudo,
            on_sudo_needed=on_sudo_needed,
            _sudo_state=_sudo_state,
        )
        # Share _SudoState so lazy elevation triggered on either view applies to
        # both immediately, while context.strict still bypasses on_permission_denied.
        self.strict: TargetFS = TargetFS(root, _sudo_state=self._sudo)
        self._on_permission_denied = on_permission_denied
        self.shared_denied_paths: list[str] = []
        self._registered_package_managers = (
            tuple(package_managers) if package_managers is not None else None
        )
        self._package_resolver = package_resolver
        self._packages: PackageState | None = None

    def _notify_denied(self, path: str) -> None:
        if self._on_permission_denied is not None:
            self._on_permission_denied(path)

    def _record_shared_denial(self, path: str) -> None:
        if path not in self.shared_denied_paths:
            self.shared_denied_paths.append(path)

    def _shared_context(self) -> SystemContext:
        """Returns a best-effort view for shared caches without scanner attribution.

        Denials on shared caches (such as global systemd unit discovery or
        package-manager detection) are collected in ``shared_denied_paths``
        rather than blamed on whichever scanner triggered the cache first.
        """
        return SystemContext(
            self.root,
            use_sudo=self.use_sudo,
            on_permission_denied=self._record_shared_denial,
            _sudo_state=self._sudo,
        )

    def snapshot(self) -> SystemSnapshot:
        """Returns already-cached system facts without triggering any filesystem I/O."""
        cached_os = self.__dict__.get("os_info")
        cached_pms = self.__dict__.get("package_managers")
        return SystemSnapshot(
            os_info=MappingProxyType(dict(cached_os or {})),
            package_managers=(
                tuple(pm.name for pm in cached_pms) if cached_pms is not None else None
            ),
            packages=self._packages,
            shared_denied_paths=tuple(self.shared_denied_paths),
        )

    def _best_effort(self, path: str | Path, fn: Callable[[], T], default: T) -> T:
        """Runs a strict TargetFS primitive, recording PermissionError as passive telemetry."""
        try:
            return fn()
        except PermissionError as exc:
            self._notify_denied(exc.filename or str(path))
            return default

    def _check_path(
        self,
        path: str | Path,
        unprivileged: Callable[[Path], bool],
        sudo_flag: str,
        *,
        follow_final: bool = True,
    ) -> bool:
        return self._best_effort(
            path,
            lambda: super(SystemContext, self)._check_path(
                path, unprivileged, sudo_flag, follow_final=follow_final
            ),
            False,
        )

    def stat(self, path: str) -> os.stat_result | None:
        """Performs an unprivileged stat, notifying on_permission_denied without elevating."""
        return self._best_effort(
            path, lambda: super(SystemContext, self).stat(path), None
        )

    def read_file(self, path: str) -> str | None:
        return self._best_effort(
            path, lambda: super(SystemContext, self).read_file(path), None
        )

    def read_file_bytes(self, path: str) -> bytes | None:
        return self._best_effort(
            path, lambda: super(SystemContext, self).read_file_bytes(path), None
        )

    def list_directory(self, path: str, full_paths: bool = False) -> list[str]:
        return self._best_effort(
            path,
            lambda: super(SystemContext, self).list_directory(
                path, full_paths=full_paths
            ),
            [],
        )

    def _raw_readlink(self, path: str) -> str | None:
        return self._best_effort(
            path, lambda: super(SystemContext, self)._raw_readlink(path), None
        )

    def detect_os_info(self) -> dict[str, str]:
        """Reads and parses distribution info from /etc/os-release or /usr/lib/os-release."""
        for path in ["/etc/os-release", "/usr/lib/os-release"]:
            if self.path_exists(path):
                try:
                    content = self.read_file(path)
                    if content is not None:
                        return parse_kv(content)
                except Exception as e:
                    logger.debug("Failed to read os-release at %s: %s", path, e)
        return {}

    @cached_property
    def os_info(self) -> dict[str, str]:
        return self.detect_os_info()

    def log_target_info(self) -> None:
        """Logs the target root path, detected OS, and host architecture."""
        logger.info("Target root: %s", self.root)

        if self.os_info:
            logger.info("Detected target OS: %s", format_os_display(self.os_info))
        else:
            logger.info(
                "Detected target system architecture: %s (os-release not found)",
                platform.machine(),
            )

    @cached_property
    def systemctl(self) -> Systemctl:
        # Build global unit state via _shared_context so unrelated unreadable
        # drop-ins do not taint whichever scanner accesses systemctl first;
        # scanner-specific read_unit() calls still use self.
        return Systemctl(self, build_context=self._shared_context())

    @cached_property
    def user_systemctl(self) -> Systemctl:
        return Systemctl(
            self,
            paths=USER_UNIT_PATHS,
            build_context=self._shared_context(),
        )

    @cached_property
    def firewall(self) -> HostFirewallPolicy:
        """Lazily reads and caches the host firewall policy once per SystemContext."""
        from nix_scribe.lib.firewall import read_host_firewall_policy

        return read_host_firewall_policy(self)

    @cached_property
    def package_managers(self) -> tuple[PackageManager, ...]:
        return tuple(self._detect_package_managers())

    @property
    def package_manager(self) -> PackageManager | None:
        managers = self.package_managers
        return managers[0] if managers else None

    def _detect_package_managers(self) -> list[PackageManager]:
        detected: list[PackageManager] = []
        if self._registered_package_managers is not None:
            candidates: Sequence[type[PackageManager]] = (
                self._registered_package_managers
            )
        else:
            from nix_scribe.lib.packages.managers import BUILTIN_PACKAGE_MANAGERS

            candidates = BUILTIN_PACKAGE_MANAGERS
        # Detect via _shared_context so denials do not taint the first scanner
        # touching package_managers; FlatpakManager probes /home/* non-promptingly.
        probe_ctx = self._shared_context()
        for pm_cls in candidates:
            pm = pm_cls()
            try:
                if pm.detect(probe_ctx):
                    logger.info("Detected package manager: %s", pm.name)
                    detected.append(pm)
            except Exception as e:
                logger.warning("Failed detecting package manager %s: %s", pm.name, e)
        if not detected:
            logger.warning("No supported package manager detected")
        return detected

    @property
    def packages(self) -> PackageState:
        if self._packages is None:
            pms = self.package_managers
            if not pms:
                self._packages = PackageState.empty()
            else:
                discovered: list[DiscoveredPackage] = []
                for pm in pms:
                    pm_pkgs = pm.discover_packages(self)
                    explicit = sum(1 for p in pm_pkgs if p.is_explicit)
                    preinstalled = sum(1 for p in pm_pkgs if p.is_preinstalled)
                    deps = sum(1 for p in pm_pkgs if p.is_dependency)
                    logger.info(
                        "Discovered %d packages via %s (%d explicit, %d preinstalled, %d dependencies)",
                        len(pm_pkgs),
                        pm.name,
                        explicit,
                        preinstalled,
                        deps,
                    )
                    discovered.extend(pm_pkgs)
                if self._package_resolver is not None:
                    resolver: PackageResolver = self._package_resolver
                else:
                    from nix_scribe.lib.packages.pkgmap_resolver import (
                        PkgmapPackageResolver,
                    )

                    resolver = PkgmapPackageResolver()
                resolved, unmapped = resolver.resolve_many(discovered)
                self._packages = PackageState(
                    packages=resolved,
                    unmapped=unmapped,
                )
        return self._packages

    @packages.setter
    def packages(self, state: PackageState | None) -> None:
        self._packages = state
