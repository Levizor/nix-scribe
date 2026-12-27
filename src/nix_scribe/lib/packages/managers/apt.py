from __future__ import annotations

import gzip
import re
from typing import TYPE_CHECKING

from nix_scribe.lib.packages.manager import PackageManager, register_package_manager
from nix_scribe.lib.packages.models import DiscoveredPackage, InstallReason
from nix_scribe.lib.parsers.apt import (
    AptHistoryRecord,
    parse_apt_history,
    parse_apt_packages_index,
    parse_dpkg_status,
    parse_extended_states,
)
from nix_scribe.lib.parsers.kv import parse_kv

if TYPE_CHECKING:
    from nix_scribe.lib.context import SystemContext

DPKG_STATUS_PATH = "/var/lib/dpkg/status"
APT_EXTENDED_STATES_PATH = "/var/lib/apt/extended_states"
APT_LISTS_DIR = "/var/lib/apt/lists"
APT_LOG_DIR = "/var/log/apt"
APT_HISTORY_LOG_PATH = "/var/log/apt/history.log"
OS_RELEASE_PATHS = ["/etc/os-release", "/usr/lib/os-release"]

_OFFICIAL_APT_HOSTS = (
    "archive.ubuntu.com",
    "security.ubuntu.com",
    "ports.ubuntu.com",
    "deb.debian.org",
    "security.debian.org",
    "ftp.debian.org",
)

# Sections for internal binary plumbing, compilation headers, or kernel artifacts.
# User-facing applications and utilities reside in admin, devel, editors, net, utils, web, etc.
EXCLUDED_DEP_SECTIONS = {
    # GObject Introspection typelibs (gir1.2-*); internal runtime bindings.
    "introspection",
    # Operating system kernel images and modules; managed via boot.kernelPackages.
    "kernel",
    # C/C++ library headers and static libraries (*-dev); compilation artifacts.
    "libdevel",
    # Shared dynamic libraries; Nix packages bundle their own runtime closures.
    "libs",
    # Meta packages (ubuntu-desktop, task-*); NixOS defines system roles natively.
    "metapackages",
    # Obsolete or transitional shared libraries retained for backward compatibility.
    "oldlibs",
}

# Essential Unix base packages (e.g. coreutils, systemd, apt) handled natively by NixOS.
BASE_PRIORITIES = {
    "important",
    "required",
}

PACKAGE_NAME_PATTERN = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9+.-]+$")


def _classify_apt_list_filename(filename: str, distro_repo: str) -> str | None:
    """Derives an origin repo label from an APT *_Packages filename."""
    if not filename.endswith("_Packages"):
        return None
    if "_dists_" in filename:
        prefix = filename.split("_dists_", 1)[0]
    else:
        prefix = filename[: -len("_Packages")]
    host = prefix.split("_", 1)[0].lower()

    if any(
        host == official or host.endswith(f".{official}")
        for official in _OFFICIAL_APT_HOSTS
    ):
        return distro_repo
    if host in ("ppa.launchpadcontent.net", "ppa.launchpad.net"):
        parts = prefix.split("_")
        if len(parts) >= 3:
            return f"ppa:{parts[1]}/{parts[2]}"
    return host or distro_repo


def _history_file_sort_key(filename: str) -> int:
    if filename == "history.log":
        return 0
    stem = filename[:-3] if filename.endswith(".gz") else filename
    parts = stem.rsplit(".", 1)
    if len(parts) == 2 and parts[1].isdigit():
        return int(parts[1])
    return 9999


class AptManager(PackageManager):
    name = "apt"

    def detect(self, context: SystemContext) -> bool:
        """Returns True if dpkg status file exists on the target root."""
        return context.path_exists(DPKG_STATUS_PATH)

    def _detect_repository(self, context: SystemContext) -> str:
        """Determines whether the target Debian derivative is Ubuntu or standard Debian."""
        for path in OS_RELEASE_PATHS:
            if context.path_exists(path):
                try:
                    content = context.read_file(path)
                    if content is None:
                        continue
                    data = parse_kv(content)
                    os_id = data.get("ID", "").lower()
                    id_like = data.get("ID_LIKE", "").lower()
                    if os_id == "ubuntu" or "ubuntu" in id_like:
                        return "ubuntu"
                except Exception:
                    pass
        return "debian"

    @staticmethod
    def _extract_explicit_packages(records: list[AptHistoryRecord]) -> set[str]:
        explicit: set[str] = set()
        for record in records:
            for pkg in record.install:
                if "automatic" not in pkg.flags:
                    explicit.add(pkg.name)

            for pkg in record.remove:
                explicit.discard(pkg.name)

            for pkg in record.purge:
                explicit.discard(pkg.name)

            if record.commandline:
                manual_match = re.search(
                    r"\bapt-mark\s+(?:manual|unmarkauto)\s+([^;\n]+)",
                    record.commandline,
                )
                if manual_match:
                    for token in manual_match.group(1).split():
                        if not token.startswith("-"):
                            pkg_name = token.split(":", 1)[0]
                            if PACKAGE_NAME_PATTERN.match(pkg_name):
                                explicit.add(pkg_name)

                auto_match = re.search(
                    r"\bapt-mark\s+(?:auto|markauto)\s+([^;\n]+)",
                    record.commandline,
                )
                if auto_match:
                    for token in auto_match.group(1).split():
                        if not token.startswith("-"):
                            pkg_name = token.split(":", 1)[0]
                            explicit.discard(pkg_name)

        return explicit

    def _read_history_explicit_packages(self, context: SystemContext) -> set[str]:
        records: list[AptHistoryRecord] = []
        if context.path_exists(APT_LOG_DIR):
            try:
                entries = context.list_directory(APT_LOG_DIR)
                history_files = [
                    entry
                    for entry in entries
                    if entry.startswith("history.log")
                    and not entry.endswith((".xz", ".bz2", ".zst", ".tmp"))
                ]
                history_files.sort(key=_history_file_sort_key, reverse=True)
                for filename in history_files:
                    path = f"{APT_LOG_DIR}/{filename}"
                    if filename.endswith(".gz"):
                        # Logrotate compresses rotated history.log files; losing them drops explicit installs.
                        raw = context.read_file_bytes(path)
                        if raw is None:
                            continue
                        try:
                            content = gzip.decompress(raw).decode(
                                "utf-8", errors="replace"
                            )
                        except (OSError, gzip.BadGzipFile):
                            continue
                    else:
                        content = context.read_file(path)
                        if content is None:
                            continue
                    records.extend(parse_apt_history(content))
            except Exception:
                pass
        elif context.path_exists(APT_HISTORY_LOG_PATH):
            try:
                content = context.read_file(APT_HISTORY_LOG_PATH)
                if content is not None:
                    records.extend(parse_apt_history(content))
            except Exception:
                pass

        return self._extract_explicit_packages(records)

    def _classify_packages(
        self,
        status_records: dict[str, dict[str, str]],
        extended_records: dict[str, dict[str, str]],
        explicit_from_history: set[str] | None = None,
    ) -> dict[str, InstallReason]:
        """Classifies installed packages into explicit, preinstalled, or dependency tiers.

        Explicit packages have Auto-Installed: 0 or are recorded in apt history.log,
        and are not essential Unix primitives.
        Preinstalled packages are non-library utilities that are not essential or base plumbing.
        Remaining installed packages are classified as dependencies.
        """
        installed_status: dict[str, dict[str, str]] = {
            name: status
            for name, status in status_records.items()
            if status.get("Status") == "install ok installed"
        }

        history_explicit = explicit_from_history or set()
        classified: dict[str, InstallReason] = {}
        for name, status in installed_status.items():
            is_base = (
                status.get("Essential") == "yes"
                or status.get("Priority") in BASE_PRIORITIES
            )
            section = status.get("Section", "").lower()
            is_excluded_section = section in EXCLUDED_DEP_SECTIONS
            auto_installed = extended_records.get(name, {}).get("Auto-Installed")

            is_explicit = (auto_installed == "0") or (
                name in history_explicit and auto_installed != "1"
            )

            if is_explicit and not is_base:
                classified[name] = InstallReason.EXPLICIT
            elif not is_base and not is_excluded_section:
                classified[name] = InstallReason.PREINSTALLED
            else:
                classified[name] = InstallReason.DEPENDENCY

        return classified

    def _read_apt_list_origins(
        self, context: SystemContext, distro_repo: str
    ) -> tuple[set[tuple[str, str]], dict[tuple[str, str], str]]:
        """Scans /var/lib/apt/lists/*_Packages to separate official and third-party repos."""
        official: set[tuple[str, str]] = set()
        third_party: dict[tuple[str, str], str] = {}
        if not context.path_exists(APT_LISTS_DIR):
            return official, third_party

        for entry in sorted(context.list_directory(APT_LISTS_DIR)):
            repo_label = _classify_apt_list_filename(entry, distro_repo)
            if repo_label is None:
                continue
            content = context.read_file(f"{APT_LISTS_DIR}/{entry}")
            if not content:
                continue
            pairs = parse_apt_packages_index(content)
            if repo_label == distro_repo:
                official.update(pairs)
            else:
                for pair in pairs:
                    third_party.setdefault(pair, repo_label)
        return official, third_party

    def discover_packages(self, context: SystemContext) -> list[DiscoveredPackage]:
        """Parses extended_states, dpkg status, and history logs to discover installed packages."""
        if not context.path_exists(DPKG_STATUS_PATH):
            return []

        status_content = context.read_file(DPKG_STATUS_PATH)
        if status_content is None:
            return []
        status_records = parse_dpkg_status(status_content)

        extended_records: dict[str, dict[str, str]] = {}
        if context.path_exists(APT_EXTENDED_STATES_PATH):
            ext_content = context.read_file(APT_EXTENDED_STATES_PATH)
            if ext_content is not None:
                extended_records = parse_extended_states(ext_content)

        explicit_from_history = self._read_history_explicit_packages(context)

        classified = self._classify_packages(
            status_records=status_records,
            extended_records=extended_records,
            explicit_from_history=explicit_from_history,
        )

        distro_repo = self._detect_repository(context)
        official_pairs, third_party_pairs = self._read_apt_list_origins(
            context, distro_repo
        )

        discovered: list[DiscoveredPackage] = []
        for pkg_name, reason in sorted(classified.items()):
            version = status_records.get(pkg_name, {}).get("Version", "")
            key = (pkg_name, version)
            if key in official_pairs:
                repo = distro_repo
            elif key in third_party_pairs:
                repo = third_party_pairs[key]
            else:
                repo = distro_repo
            discovered.append(
                DiscoveredPackage(name=pkg_name, repository=repo, reason=reason)
            )
        return discovered


register_package_manager(AptManager)
