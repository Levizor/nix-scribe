"""Discovers installed Flatpak applications from system and per-user OSTree trees.

Reads /var/lib/flatpak/app and /home/*/.local/share/flatpak/app, resolving each
app's remote from <base>/repo/refs/remotes/<remote>/app/<app-id> with a "flatpak"
fallback when no remote ref exists. Runtimes and extensions are skipped.
"""

from __future__ import annotations

import re
from collections import defaultdict
from typing import TYPE_CHECKING

from nix_scribe.lib.packages.manager import PackageManager
from nix_scribe.lib.packages.models import DiscoveredPackage, InstallReason
from nix_scribe.lib.target_fs import TargetFS

if TYPE_CHECKING:
    from nix_scribe.lib.context import SystemContext

# Reverse-DNS Flatpak app ID with at least three dot-separated segments.
_FLATPAK_APP_ID_RE = re.compile(
    r"^[A-Za-z0-9_][A-Za-z0-9_-]*(\.[A-Za-z0-9_][A-Za-z0-9_-]*){2,}$"
)


def is_valid_flatpak_app_id(app_id: str) -> bool:
    """Returns True if app_id matches the reverse-DNS Flatpak application ID format."""
    if not app_id or app_id.startswith("."):
        return False
    return bool(_FLATPAK_APP_ID_RE.match(app_id))


def parse_flatpak_ref_remote(ref_parts: tuple[str, ...]) -> tuple[str, str] | None:
    """Extracts (remote, app_id) from an OSTree remote ref path tuple, ignoring runtimes."""
    if len(ref_parts) < 5:
        return None
    if ref_parts[0] != "refs" or ref_parts[1] != "remotes" or ref_parts[3] != "app":
        return None

    remote = ref_parts[2]
    app_id = ref_parts[4]
    if not remote or remote.startswith("."):
        return None
    if not is_valid_flatpak_app_id(app_id):
        return None
    return (remote, app_id)


SYSTEM_FLATPAK_DIR = "/var/lib/flatpak"
USER_HOME_DIR = "/home"
USER_FLATPAK_SUBDIR = ".local/share/flatpak"
FALLBACK_FLATPAK_REPO = "flatpak"


class FlatpakManager(PackageManager):
    name = "flatpak"

    def _installation_dirs(self, context: SystemContext) -> list[str]:
        bases: list[str] = []
        if context.is_dir(f"{SYSTEM_FLATPAK_DIR}/app"):
            bases.append(SYSTEM_FLATPAK_DIR)

        # Intentional /home exception: GUI stores frequently install Flatpaks with --user.
        # Probe with a non-prompting TargetFS (on_sudo_needed=None) so other users'
        # mode-0700 homes never initiate a sudo prompt, notify on_permission_denied,
        # or trigger --strict failures (still reuses sudo if already active).
        probe_fs = TargetFS(context.root, use_sudo=context.use_sudo)
        try:
            users = probe_fs.list_directory(USER_HOME_DIR)
        except PermissionError:
            users = []
        for user in users:
            user_base = f"{USER_HOME_DIR}/{user}/{USER_FLATPAK_SUBDIR}"
            try:
                if probe_fs.is_dir(f"{user_base}/app"):
                    bases.append(user_base)
            except PermissionError:
                continue

        return bases

    def _read_remote_apps(
        self, context: SystemContext, base_dir: str
    ) -> dict[str, list[str]]:
        remotes_dir = f"{base_dir}/repo/refs/remotes"
        remotes_by_app: dict[str, list[str]] = defaultdict(list)

        for remote in context.list_directory(remotes_dir):
            remote_apps_dir = f"{remotes_dir}/{remote}/app"
            for entry in context.list_directory(remote_apps_dir):
                parsed = parse_flatpak_ref_remote(
                    ("refs", "remotes", remote, "app", entry)
                )
                if parsed is None:
                    continue
                parsed_remote, app_id = parsed
                if context.is_dir(f"{remote_apps_dir}/{app_id}"):
                    remotes_by_app[app_id].append(parsed_remote)

        return remotes_by_app

    def detect(self, context: SystemContext) -> bool:
        """Returns True if a system or per-user Flatpak app directory exists."""
        return bool(self._installation_dirs(context))

    def discover_packages(self, context: SystemContext) -> list[DiscoveredPackage]:
        """Discovers installed Flatpak apps with their OSTree origin remotes."""
        seen: set[tuple[str, str]] = set()

        for base_dir in self._installation_dirs(context):
            app_dir = f"{base_dir}/app"
            installed_apps = [
                entry
                for entry in context.list_directory(app_dir)
                if is_valid_flatpak_app_id(entry)
                and context.is_dir(f"{app_dir}/{entry}")
            ]
            if not installed_apps:
                continue

            remotes_by_app = self._read_remote_apps(context, base_dir)
            for app_id in installed_apps:
                remotes = remotes_by_app.get(app_id)
                if remotes:
                    for remote in remotes:
                        seen.add((app_id, remote))
                else:
                    # Keep origin honest when installed from a local bundle or removed remote.
                    seen.add((app_id, FALLBACK_FLATPAK_REPO))

        return [
            DiscoveredPackage(
                name=app_id,
                repository=remote,
                reason=InstallReason.EXPLICIT,
            )
            for app_id, remote in sorted(seen)
        ]
