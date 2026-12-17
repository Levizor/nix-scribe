from __future__ import annotations

import logging
import os
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from nix_scribe.lib.context import SystemContext

logger = logging.getLogger(__name__)

UNIT_SUFFIXES = (".service", ".socket", ".timer", ".mount", ".target", ".path")

SYSTEM_UNIT_PATHS = [
    "/lib/systemd/system",
    "/usr/lib/systemd/system",
    "/etc/systemd/system",
]

USER_UNIT_PATHS = [
    "/lib/systemd/user",
    "/usr/lib/systemd/user",
    "/etc/systemd/user",
]


class Systemctl:
    def __init__(
        self,
        system_context: SystemContext,
        paths: list[str] | None = None,
    ):
        self.context = system_context
        self._paths = list(paths) if paths is not None else list(SYSTEM_UNIT_PATHS)
        self._existing: set[str] = set()
        self._enabled: set[str] = set()
        self._masked: set[str] = set()
        self._build_state()

    def _build_state(self) -> None:
        for base in self._paths:
            if not self.context.path_exists(base):
                continue

            logger.debug("Scanning systemd units in %s", base)
            for item in self.context.list_directory(base):
                guest_path = f"{base}/{item}"
                if item.endswith(UNIT_SUFFIXES):
                    self._process_unit(guest_path, base)
                elif item.endswith(".wants") or item.endswith(".requires"):
                    for link in self.context.list_directory(guest_path):
                        if link.endswith(UNIT_SUFFIXES):
                            self._process_dependency(f"{guest_path}/{link}", guest_path)

        logger.debug(
            "Built systemctl state: %d units discovered, %d enabled, %d masked",
            len(self._existing),
            len(self._enabled),
            len(self._masked),
        )

    def _is_masked(self, path: str) -> bool:
        return self.context.is_masked(path)

    def _target_exists(self, path: str, guest_parent: str) -> bool:
        if not self.context.is_symlink(path):
            return True
        target = self.context.readlink(path)
        if not target:
            return False

        if os.path.isabs(target):
            return self.context.path_exists(target)

        guest_path = os.path.normpath(f"{guest_parent}/{target}")
        return self.context.path_exists(guest_path)

    def _process_unit(self, path: str, guest_parent: str) -> None:
        name = os.path.basename(path)
        if self._is_masked(path):
            self._masked.add(name)
            self._existing.discard(name)
            logger.debug("Systemd unit %s is masked", name)
        else:
            self._existing.add(name)
            self._masked.discard(name)

            if self.context.is_symlink(path):
                target = self.context.readlink(path)
                if target:
                    target_name = os.path.basename(target)
                    if target_name.endswith(UNIT_SUFFIXES) and self._target_exists(
                        path, guest_parent
                    ):
                        self._enabled.add(target_name)
                        logger.debug(
                            "Systemd unit %s enabled via symlink in %s",
                            target_name,
                            guest_parent,
                        )

    def _process_dependency(self, path: str, guest_parent: str) -> None:
        name = os.path.basename(path)
        if self._is_masked(path):
            self._enabled.discard(name)
        elif self._target_exists(path, guest_parent):
            self._enabled.add(name)
            logger.debug(
                "Systemd unit %s enabled via dependency %s", name, guest_parent
            )
            if self.context.is_symlink(path):
                target = self.context.readlink(path)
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
