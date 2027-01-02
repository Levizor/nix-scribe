from __future__ import annotations

import logging
import os
import posixpath
from collections.abc import Sequence
from typing import TYPE_CHECKING

from nix_scribe.lib.config_reader import collect_shadowed_files
from nix_scribe.lib.parsers.systemd import SystemdUnit, parse_systemd_unit_files

if TYPE_CHECKING:
    from nix_scribe.lib.target_fs import TargetFS

logger = logging.getLogger(__name__)

UNIT_SUFFIXES = (".service", ".socket", ".timer", ".mount", ".target", ".path")

SYSTEM_UNIT_PATHS = [
    "/lib/systemd/system",
    "/usr/lib/systemd/system",
    "/run/systemd/system",
    "/etc/systemd/system",
]

USER_UNIT_PATHS = [
    "/lib/systemd/user",
    "/usr/lib/systemd/user",
    "/run/systemd/user",
    "/etc/systemd/user",
]


class Systemctl:
    def __init__(
        self,
        system_context: TargetFS,
        paths: list[str] | None = None,
        *,
        build_context: TargetFS | None = None,
    ):
        self.context = system_context
        self._paths = list(paths) if paths is not None else list(SYSTEM_UNIT_PATHS)
        self._existing: set[str] = set()
        self._enabled: set[str] = set()
        self._masked: set[str] = set()
        self._build_state(build_context or system_context)

    def _build_state(self, fs: TargetFS) -> None:
        for base in self._paths:
            if not fs.path_exists(base):
                continue

            logger.debug("Scanning systemd units in %s", base)
            for item in fs.list_directory(base):
                guest_path = f"{base}/{item}"
                if item.endswith(UNIT_SUFFIXES):
                    self._process_unit(fs, guest_path, base)
                elif item.endswith(".wants") or item.endswith(".requires"):
                    for link in fs.list_directory(guest_path):
                        if link.endswith(UNIT_SUFFIXES):
                            self._process_dependency(
                                fs, f"{guest_path}/{link}", guest_path
                            )

        logger.debug(
            "Built systemctl state: %d units discovered, %d enabled, %d masked",
            len(self._existing),
            len(self._enabled),
            len(self._masked),
        )

    def _target_exists(self, fs: TargetFS, path: str, guest_parent: str) -> bool:
        if not fs.is_symlink(path):
            return True
        target = fs.readlink(path)
        if not target:
            return False

        if os.path.isabs(target):
            return fs.path_exists(target)

        guest_path = os.path.normpath(f"{guest_parent}/{target}")
        return fs.path_exists(guest_path)

    def _process_unit(self, fs: TargetFS, path: str, guest_parent: str) -> None:
        name = os.path.basename(path)
        if fs.is_masked(path):
            self._masked.add(name)
            self._existing.discard(name)
            logger.debug("Systemd unit %s is masked", name)
        else:
            self._existing.add(name)
            self._masked.discard(name)

            # Only direct symlinks under /etc/systemd/* are enablement aliases (e.g.
            # display-manager.service -> gdm.service). Direct symlinks in /lib or
            # /usr/lib (e.g. gdm3.service -> gdm.service) are vendor unit aliases.
            if guest_parent.startswith("/etc/") and fs.is_symlink(path):
                target = fs.readlink(path)
                if target:
                    target_name = os.path.basename(target)
                    if target_name.endswith(UNIT_SUFFIXES) and self._target_exists(
                        fs, path, guest_parent
                    ):
                        self._enabled.add(target_name)
                        logger.debug(
                            "Systemd unit %s enabled via symlink in %s",
                            target_name,
                            guest_parent,
                        )

    def _process_dependency(self, fs: TargetFS, path: str, guest_parent: str) -> None:
        name = os.path.basename(path)
        if fs.is_masked(path):
            self._enabled.discard(name)
        elif self._target_exists(fs, path, guest_parent):
            self._enabled.add(name)
            logger.debug(
                "Systemd unit %s enabled via dependency %s", name, guest_parent
            )
            if fs.is_symlink(path):
                target = fs.readlink(path)
                if target:
                    target_name = os.path.basename(target)
                    if (
                        target_name != name
                        and "@" not in target_name
                        and target_name.endswith(UNIT_SUFFIXES)
                    ):
                        self._enabled.add(target_name)
                        logger.debug(
                            "Systemd unit %s enabled via aliased dependency %s",
                            target_name,
                            guest_parent,
                        )

    def _normalize_unit_name(self, unit: str) -> str:
        if unit.endswith(UNIT_SUFFIXES):
            return unit
        return f"{unit}.service"

    def _get_template_base(self, unit: str) -> str:
        if "@" not in unit:
            return unit
        prefix = unit.split("@", 1)[0]
        for suffix in UNIT_SUFFIXES:
            if unit.endswith(suffix):
                return f"{prefix}@{suffix}"
        return f"{prefix}@.service"

    def exists(self, unit: str) -> bool:
        name = self._normalize_unit_name(unit)
        base_name = self._get_template_base(name)
        res = (
            name in self._existing or base_name in self._existing
        ) and name not in self._masked
        logger.debug("systemctl.exists(%s) -> %s", unit, res)
        return res

    def is_enabled(self, unit: str) -> bool:
        name = self._normalize_unit_name(unit)
        res = name in self._enabled and name not in self._masked and self.exists(name)
        logger.debug("systemctl.is_enabled(%s) -> %s", unit, res)
        return res

    def unit_activation(self, service: str, socket: str) -> tuple[bool, bool, bool]:
        """Returns (active, service_enabled, socket_enabled) for a socket-activated service."""
        service_enabled = self.is_enabled(service)
        socket_enabled = self.exists(service) and self.is_enabled(socket)
        return (service_enabled or socket_enabled), service_enabled, socket_enabled

    def enabled_instances(self, template: str) -> list[str]:
        """Return sorted enabled, non-masked instances of a template unit."""
        base = self._get_template_base(self._normalize_unit_name(template))
        if "@" not in base:
            return []
        prefix, suffix = base.split("@", 1)
        prefix_at = f"{prefix}@"
        return sorted(
            name
            for name in self._enabled
            if name.startswith(prefix_at)
            and name.endswith(suffix)
            and name != base
            and self.is_enabled(name)
        )

    def is_disabled(self, unit: str) -> bool:
        if not self.exists(unit):
            return False
        name = self._normalize_unit_name(unit)
        res = name not in self._enabled
        logger.debug("systemctl.is_disabled(%s) -> %s", unit, res)
        return res

    def is_masked(self, unit: str) -> bool:
        name = self._normalize_unit_name(unit)
        res = name in self._masked
        logger.debug("systemctl.is_masked(%s) -> %s", unit, res)
        return res

    def _resolve_base_unit(
        self, unit_name: str, dirs: list[str]
    ) -> tuple[str | None, bool]:
        for directory in dirs:
            candidate = posixpath.join(directory, unit_name)
            if not (
                self.context.is_symlink(candidate)
                or self.context.path_exists(candidate)
            ):
                continue
            if self.context.is_masked(candidate):
                return None, True
            if self.context.is_file(candidate):
                return candidate, False
            # A higher-precedence broken symlink or non-file shadows lower directories.
            return None, False
        return None, False

    def read_unit(
        self,
        unit: str,
        *,
        include_base: bool = True,
        search_paths: Sequence[str] | None = None,
    ) -> SystemdUnit | None:
        """Resolve and parse a systemd unit and its drop-ins with standard precedence.

        ``search_paths`` (when provided) is ordered highest-to-lowest precedence.
        By default searches ``reversed(self._paths)`` (``/etc`` > ``/run`` >
        ``/usr/lib`` > ``/lib``). Returns ``None`` if the unit is masked or no
        readable unit/drop-in files are found.
        """
        unit_name = self._normalize_unit_name(unit)
        template_base = self._get_template_base(unit_name)
        dirs = (
            list(search_paths)
            if search_paths is not None
            else list(reversed(self._paths))
        )

        base_path, masked = self._resolve_base_unit(unit_name, dirs)
        if masked:
            return None

        if base_path is None and template_base != unit_name:
            tmpl_path, tmpl_masked = self._resolve_base_unit(template_base, dirs)
            if tmpl_masked:
                return None
            base_path = tmpl_path

        paths: list[str] = []
        if include_base and base_path is not None:
            paths.append(base_path)

        if template_base != unit_name:
            paths.extend(
                collect_shadowed_files(
                    self.context,
                    [posixpath.join(d, f"{template_base}.d") for d in dirs],
                    suffix=".conf",
                )
            )
        paths.extend(
            collect_shadowed_files(
                self.context,
                [posixpath.join(d, f"{unit_name}.d") for d in dirs],
                suffix=".conf",
            )
        )

        if not paths:
            return None

        contents: list[str] = []
        for path in paths:
            text = self.context.read_file(path)
            if text is not None:
                contents.append(text)

        if not contents:
            return None

        return parse_systemd_unit_files(contents)
