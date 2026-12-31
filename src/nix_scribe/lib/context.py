from __future__ import annotations

import errno
import fnmatch
import logging
import os
import platform
import posixpath
import re
import shutil
import sqlite3
import stat as stat_module
import subprocess
from collections import deque
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from functools import cached_property
from pathlib import Path
from typing import TYPE_CHECKING, Literal, Optional, TypeVar

from nix_scribe.lib.packages import (
    DiscoveredPackage,
    PackageManager,
    PackageResolver,
    PackageState,
)
from nix_scribe.lib.parsers.kv import parse_kv
from nix_scribe.lib.systemctl import USER_UNIT_PATHS, Systemctl

if TYPE_CHECKING:
    from nix_scribe.lib.firewall import HostFirewallPolicy

logger = logging.getLogger(__name__)

T = TypeVar("T")

COMMON_TARGET_BINARIES_PATHS = [
    "/usr/bin",
    "/bin",
    "/usr/sbin",
    "/sbin",
    "/usr/local/bin",
]

LIB_DIR_GENERIC = "/usr/lib"
LIB_DIR_64_SPLIT = "/usr/lib64"
LIB_DIRS_64_BASE = (
    "/usr/lib/x86_64-linux-gnu",
    "/usr/lib/aarch64-linux-gnu",
    LIB_DIR_64_SPLIT,
)
LIB_DIRS_32_BASE = (
    "/usr/lib32",
    "/usr/lib/i386-linux-gnu",
)
# Ordered Arch/generic -> Fedora -> Debian/Ubuntu multiarch.
MULTIARCH_LIB_DIRS = (
    LIB_DIR_GENERIC,
    LIB_DIR_64_SPLIT,
    "/usr/lib/x86_64-linux-gnu",
    "/usr/lib/aarch64-linux-gnu",
)

MAX_SYMLINK_DEPTH = 40
_GLOB_CHARS_RE = re.compile(r"[*?\[\]]")


def lib_dirs(subdir: str = "", *, include_32bit: bool = False) -> tuple[str, ...]:
    """Returns canonical distro library directories joined with an optional subpath."""
    bases = (
        (*MULTIARCH_LIB_DIRS, *LIB_DIRS_32_BASE)
        if include_32bit
        else MULTIARCH_LIB_DIRS
    )
    if not subdir:
        return bases
    clean = subdir.lstrip("/")
    return tuple(posixpath.join(base, clean) for base in bases)


def format_os_display(os_info: dict[str, str], arch: str | None = None) -> str:
    """Formats os-release metadata and architecture into a single display string."""
    resolved_arch = arch or platform.machine()
    pretty_name = os_info.get("PRETTY_NAME") or os_info.get("NAME")
    version = os_info.get("VERSION_ID") or os_info.get("VERSION")
    if not pretty_name:
        return resolved_arch
    version_str = f" {version}" if version and version not in pretty_name else ""
    return f"{pretty_name}{version_str} ({resolved_arch})"


class _CommandError(RuntimeError):
    """Internal error raised when a privileged helper subprocess fails."""

    def __init__(self, stderr: str, *, returncode: int | None = None) -> None:
        self.stderr = stderr.strip()
        self.returncode = returncode
        msg = f"Command failed: {self.stderr}" if self.stderr else "Command failed"
        super().__init__(msg)


class SystemContext:
    def __init__(
        self,
        root: Path,
        use_sudo: bool = False,
        *,
        request_elevation: Callable[[str], bool] | None = None,
        on_permission_denied: Callable[[str], None] | None = None,
        package_managers: Sequence[type[PackageManager]] | None = None,
        package_resolver: PackageResolver | None = None,
    ):
        self.root = root
        self._sudo_state: Literal["unknown", "granted", "declined"] = (
            "granted" if use_sudo else "unknown"
        )
        self._request_elevation = request_elevation
        self._on_permission_denied = on_permission_denied
        self._denial_capture_stack: list[tuple[list[str], bool]] = []
        self._suppress_denial_depth: int = 0
        self._registered_package_managers = (
            tuple(package_managers) if package_managers is not None else None
        )
        self._package_resolver = package_resolver
        self._packages: PackageState | None = None

    @property
    def use_sudo(self) -> bool:
        return self._sudo_state == "granted"

    @use_sudo.setter
    def use_sudo(self, value: bool) -> None:
        if value:
            self._mark_sudo_granted()
        elif self._sudo_state == "granted":
            self._sudo_state = "unknown"

    @contextmanager
    def capture_permission_denials(
        self, *, isolate: bool = False
    ) -> Iterator[list[str]]:
        """Captures paths denied due to permissions within the active block.

        When ``isolate=True``, denials are captured only in this block (and any
        nested non-isolated blocks inside it) without propagating to outer frames
        or ``on_permission_denied``.
        """
        bucket: list[str] = []
        self._denial_capture_stack.append((bucket, isolate))
        try:
            yield bucket
        finally:
            self._denial_capture_stack.pop()

    @contextmanager
    def suppress_permission_denials(self) -> Iterator[None]:
        """Suppresses permission-denied recording for opportunistic probes."""
        self._suppress_denial_depth += 1
        try:
            yield
        finally:
            self._suppress_denial_depth -= 1

    def _record_permission_denied(self, path: str) -> None:
        if self._suppress_denial_depth > 0:
            return
        isolated = False
        for bucket, is_isolated in reversed(self._denial_capture_stack):
            if path not in bucket:
                bucket.append(path)
            if is_isolated:
                isolated = True
                break
        if not isolated and self._on_permission_denied is not None:
            self._on_permission_denied(path)

    def record_permission_denied(self, *paths: str) -> None:
        """Records previously captured permission-denied paths into the active capture frame."""
        for path in paths:
            self._record_permission_denied(path)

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
        return Systemctl(self)

    @cached_property
    def user_systemctl(self) -> Systemctl:
        return Systemctl(self, paths=USER_UNIT_PATHS)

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
        for pm_cls in candidates:
            pm = pm_cls()
            try:
                if pm.detect(self):
                    logger.info("Detected package manager: %s", pm.name)
                    detected.append(pm)
            except Exception as e:
                logger.warning("Failed detecting package manager %s: %s", pm.name, e)
        if not detected:
            logger.warning("No supported package manager detected")
        return detected

    @property
    def cached_packages(self) -> PackageState | None:
        """Returns already-discovered packages without triggering package discovery."""
        return self._packages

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

    def root_path(self, path: str) -> Path:
        """
        Return a path lexically anchored inside self.root without escaping above it.
        """
        rel = posixpath.normpath("/" + path).lstrip("/")
        return self.root / rel if rel else self.root

    def resolve_path(self, path: str, *, follow_final: bool = True) -> Path:
        """Resolves a guest path inside self.root, confining all symlinks to self.root."""
        if self.root == Path("/"):
            return self.root_path(path)

        normalized = posixpath.normpath("/" + path)
        remaining = deque(part for part in normalized.split("/") if part)
        resolved_parts: list[str] = []
        symlinks_followed = 0

        while remaining:
            part = remaining.popleft()
            if part in ("", "."):
                continue
            if part == "..":
                if resolved_parts:
                    resolved_parts.pop()
                continue

            is_last = not remaining
            candidate_parts = [*resolved_parts, part]
            if is_last and not follow_final:
                resolved_parts = candidate_parts
                break

            candidate_path = self.root.joinpath(*candidate_parts)
            try:
                st = os.lstat(candidate_path)
            except (FileNotFoundError, NotADirectoryError, PermissionError):
                resolved_parts = [*candidate_parts, *remaining]
                break

            if stat_module.S_ISLNK(st.st_mode):
                symlinks_followed += 1
                if symlinks_followed > MAX_SYMLINK_DEPTH:
                    raise OSError(
                        errno.ELOOP,
                        "Too many levels of symbolic links",
                        path,
                    )
                try:
                    target = os.readlink(candidate_path)
                except OSError:
                    resolved_parts = [*candidate_parts, *remaining]
                    break

                target_parts = [p for p in target.split("/") if p]
                if target.startswith("/"):
                    resolved_parts = []
                remaining.extendleft(reversed(target_parts))
            else:
                resolved_parts = candidate_parts

        return self.root.joinpath(*resolved_parts) if resolved_parts else self.root

    def _privileged_test(self, rpath: Path, flag: str) -> bool:
        try:
            self._run_command(["sudo", "-n", "test", flag, str(rpath)], text=True)
            return True
        except _CommandError as e:
            # `test` returns exit code 1 with empty stderr when the predicate is false;
            # non-1 exits or non-empty stderr indicate sudo/test itself failed.
            if e.returncode == 1 and not e.stderr:
                return False
            raise

    def _check_path(
        self,
        path: str | Path,
        unprivileged: Callable[[Path], bool],
        sudo_flag: str,
        *,
        follow_final: bool = True,
    ) -> bool:
        try:
            rpath = (
                self.resolve_path(path, follow_final=follow_final)
                if isinstance(path, str)
                else path
            )
            return self._with_elevation(
                str(path),
                unprivileged=lambda: unprivileged(rpath),
                privileged=lambda: self._privileged_test(rpath, sudo_flag),
            )
        except (FileNotFoundError, NotADirectoryError, PermissionError):
            return False
        except OSError as e:
            if e.errno == errno.ELOOP:
                return False
            raise

    def path_exists(self, path: str | Path) -> bool:
        return self._check_path(path, lambda p: p.stat() is not None, "-e")

    def is_symlink(self, path: str | Path) -> bool:
        return self._check_path(
            path,
            lambda p: stat_module.S_ISLNK(p.lstat().st_mode),
            "-h",
            follow_final=False,
        )

    def is_masked(self, path: str) -> bool:
        """Returns True when path is a symlink that resolves to /dev/null."""
        guest_path = posixpath.normpath("/" + path.lstrip("/"))
        if not self.is_symlink(guest_path):
            return False
        target = self.readlink(guest_path, recursive=True)
        return (
            target is not None
            and posixpath.normpath("/" + target.lstrip("/")) == "/dev/null"
        )

    def stat(self, path: str) -> os.stat_result | None:
        """Performs an unprivileged stat, recording permission denials without elevating.

        May still record denials under sudo on mode-0700 parents (which can trigger
        ``--strict`` failures).
        """
        try:
            resolved = self.resolve_path(path)
            return resolved.stat()
        except PermissionError:
            self._record_permission_denied(path)
            return None
        except OSError:
            return None

    def is_dir(self, path: str) -> bool:
        return self._check_path(
            path, lambda p: stat_module.S_ISDIR(p.stat().st_mode), "-d"
        )

    def is_file(self, path: str) -> bool:
        return self._check_path(
            path, lambda p: stat_module.S_ISREG(p.stat().st_mode), "-f"
        )

    def is_setuid(self, path: str) -> bool:
        st = self.stat(path)
        return bool(st is not None and (st.st_mode & stat_module.S_ISUID))

    def has_separate_lib64(self) -> bool:
        """Returns True when /usr/lib64 and /usr/lib are distinct directories."""
        lib_stat = self.stat(LIB_DIR_GENERIC)
        lib64_stat = self.stat(LIB_DIR_64_SPLIT)
        if lib_stat is None or lib64_stat is None:
            return False
        if not (
            stat_module.S_ISDIR(lib_stat.st_mode)
            and stat_module.S_ISDIR(lib64_stat.st_mode)
        ):
            return False
        return (lib64_stat.st_dev, lib64_stat.st_ino) != (
            lib_stat.st_dev,
            lib_stat.st_ino,
        )

    def has_32bit_library(self, *rel_paths: str) -> bool:
        """Returns True if any relative library path is installed for 32-bit multilib.

        Checks Arch/Debian/Ubuntu multilib roots directly, and requires both
        `/usr/lib64` and `/usr/lib` on split-lib64 distros (Fedora) so Arch's
        `/usr/lib64 -> lib` symlink and Ubuntu's loader-only `/usr/lib64` do not match.
        """
        split_lib64 = self.has_separate_lib64()
        for rel_path in rel_paths:
            clean = rel_path.lstrip("/")
            if any(
                self.is_file(posixpath.join(base, clean)) for base in LIB_DIRS_32_BASE
            ):
                return True
            if (
                split_lib64
                and self.is_file(posixpath.join(LIB_DIR_64_SPLIT, clean))
                and self.is_file(posixpath.join(LIB_DIR_GENERIC, clean))
            ):
                return True
        return False

    def find_executable_path(self, name: str) -> Optional[str]:
        if self.root == Path("/"):
            return shutil.which(name)

        for bin_dir in COMMON_TARGET_BINARIES_PATHS:
            guest_path = f"{bin_dir}/{name}"
            if self.is_file(guest_path):
                path = self.root_path(guest_path)
                logger.debug(f"Found executable: {path}")
                return str(path)
        logger.debug(f"Could not find an executable with the name: {name}")

    def _run_command(
        self, command: list[str], text: bool = False
    ) -> subprocess.CompletedProcess:
        logger.debug(f"Running command: {command}")
        try:
            return subprocess.run(
                command,
                check=True,
                capture_output=True,
                text=text,
            )
        except FileNotFoundError as e:
            raise _CommandError("sudo binary not found") from e
        except subprocess.CalledProcessError as e:
            err = e.stderr.decode() if isinstance(e.stderr, bytes) else (e.stderr or "")
            raise _CommandError(err, returncode=e.returncode) from e

    def _mark_sudo_granted(self) -> None:
        self._sudo_state = "granted"
        # Keep non-empty os_info; invalidate caches that may gain visibility under sudo.
        if not self.__dict__.get("os_info"):
            self.__dict__.pop("os_info", None)
        for attr in ("systemctl", "user_systemctl", "package_managers", "firewall"):
            self.__dict__.pop(attr, None)

    def _with_elevation(
        self,
        path: str,
        unprivileged: Callable[[], T],
        privileged: Callable[[], T],
        *,
        missing_check_flag: str | None = None,
        rpath: Path | None = None,
    ) -> T:
        try:
            return unprivileged()
        except PermissionError as exc:
            if (
                self._sudo_state == "unknown"
                and self._request_elevation is not None
                and self._suppress_denial_depth == 0
            ):
                granted = self._request_elevation(path)
                if granted and self._sudo_state != "granted":
                    self._mark_sudo_granted()
                elif not granted:
                    self._sudo_state = "declined"

            if self._sudo_state == "granted":
                logger.debug("Falling back to privileged access for %s", path)
                try:
                    return privileged()
                except RuntimeError as priv_exc:
                    if missing_check_flag is not None and rpath is not None:
                        try:
                            if not self._privileged_test(rpath, missing_check_flag):
                                raise FileNotFoundError(path) from priv_exc
                        except RuntimeError:
                            pass
                    logger.warning(
                        "Privileged access failed for %s: %s", path, priv_exc
                    )
                    self._record_permission_denied(path)
                    raise PermissionError(
                        f"Privileged access failed for {path}"
                    ) from priv_exc

            logger.debug("Permission denied accessing %s without elevation", path)
            self._record_permission_denied(path)
            raise PermissionError(f"Permission denied accessing {path}") from exc

    def verify_sudo(self) -> bool:
        # Try passwordless `sudo -n true` before `sudo -v`; cloud images with
        # NOPASSWD:ALL and a locked password reject `sudo -v`.
        def _probe_non_interactive() -> bool:
            subprocess.run(["sudo", "-n", "true"], check=True, capture_output=True)
            self._mark_sudo_granted()
            return True

        try:
            return _probe_non_interactive()
        except FileNotFoundError:
            self._sudo_state = "declined"
            logger.debug("sudo binary not found")
            return False
        except subprocess.CalledProcessError:
            pass

        try:
            subprocess.run(["sudo", "-v"], check=True)
            # Confirm non-interactive `sudo -n` works (e.g. not timestamp_timeout=0).
            return _probe_non_interactive()
        except (subprocess.CalledProcessError, FileNotFoundError):
            self._sudo_state = "declined"
            logger.debug("Sudo verification failed")
            return False

    def read_optional_file(self, path: str) -> str | None:
        """Returns file contents if path is a readable regular file, else None."""
        if not self.is_file(path):
            return None
        return self.read_file(path)

    def read_file(self, path: str) -> str | None:
        try:
            rpath = self.resolve_path(path)
            return self._with_elevation(
                path,
                unprivileged=lambda: rpath.read_text(encoding="utf-8"),
                privileged=lambda: self._run_command(
                    ["sudo", "-n", "cat", str(rpath)], text=True
                ).stdout,
                missing_check_flag="-f",
                rpath=rpath,
            )
        except (FileNotFoundError, PermissionError):
            return None
        except (OSError, UnicodeDecodeError, RuntimeError) as e:
            logger.warning("Failed to read %s: %s", path, e)
            return None

    def read_file_bytes(self, path: str) -> bytes | None:
        try:
            rpath = self.resolve_path(path)
            return self._with_elevation(
                path,
                unprivileged=lambda: rpath.read_bytes(),
                privileged=lambda: self._run_command(
                    ["sudo", "-n", "cat", str(rpath)]
                ).stdout,
                missing_check_flag="-f",
                rpath=rpath,
            )
        except (FileNotFoundError, PermissionError):
            return None
        except (OSError, RuntimeError) as e:
            logger.warning("Failed to read %s: %s", path, e)
            return None

    def list_directory(self, path: str, full_paths: bool = False) -> list[str]:
        try:
            rpath = self.resolve_path(path)
            entries = self._with_elevation(
                path,
                unprivileged=lambda: sorted(os.listdir(rpath)),
                privileged=lambda: sorted(
                    self._run_command(
                        ["sudo", "-n", "ls", "-1A", str(rpath)], text=True
                    ).stdout.splitlines()
                ),
                missing_check_flag="-d",
                rpath=rpath,
            )
        except (FileNotFoundError, NotADirectoryError, PermissionError, RuntimeError):
            return []
        except OSError as e:
            if e.errno == errno.ELOOP:
                return []
            raise

        if full_paths:
            return [os.path.join(path, entry) for entry in entries]
        return entries

    def list_files(
        self,
        directory: str,
        *,
        suffix: str | None = None,
        full_paths: bool = True,
    ) -> list[str]:
        """Lists sorted non-masked regular files in directory as full paths or basenames."""
        files: list[str] = []
        for entry in self.list_directory(directory):
            if suffix is not None and not entry.endswith(suffix):
                continue
            path = posixpath.join(directory, entry)
            if self.is_masked(path) or not self.is_file(path):
                continue
            files.append(path if full_paths else entry)
        return files

    def glob(self, pattern: str) -> list[str]:
        """Expands POSIX glob patterns against the target root and returns sorted matching files."""
        normalized = posixpath.normpath(pattern)
        if not _GLOB_CHARS_RE.search(normalized):
            return [normalized] if self.is_file(normalized) else []

        parts = [p for p in normalized.split("/") if p]
        candidates = ["/"]
        for part in parts:
            next_candidates: list[str] = []
            has_glob = bool(_GLOB_CHARS_RE.search(part))
            for base in candidates:
                if has_glob:
                    if not self.is_dir(base):
                        continue
                    for entry in self.list_directory(base):
                        if fnmatch.fnmatchcase(entry, part):
                            next_candidates.append(posixpath.join(base, entry))
                else:
                    child = posixpath.join(base, part)
                    if self.path_exists(child):
                        next_candidates.append(child)
            candidates = next_candidates
            if not candidates:
                break

        return [p for p in sorted(candidates) if self.is_file(p)]

    def read_directory_files(self, path: str) -> list[str]:
        result = []
        for filename in self.list_directory(path):
            file_path = os.path.join(path, filename)
            content = self.read_file(file_path)
            if content is not None:
                result.append(content)

        return result

    def _raw_readlink(self, path: str) -> str | None:
        try:
            rpath = self.resolve_path(path, follow_final=False)
            return self._with_elevation(
                path,
                unprivileged=lambda: os.readlink(rpath),
                privileged=lambda: self._run_command(
                    ["sudo", "-n", "readlink", str(rpath)], text=True
                ).stdout.rstrip("\r\n"),
                missing_check_flag="-h",
                rpath=rpath,
            )
        except (OSError, RuntimeError):
            return None

    def readlink(self, path: str, recursive: bool = False) -> str | None:
        """
        Reads a symbolic link. If recursive is True, it will resolve all symlinks (like readlink -f).
        Returns the link target, or None if the link cannot be resolved.
        """
        if not recursive:
            return self._raw_readlink(path)

        current_path = path
        seen = set()

        while True:
            if current_path in seen:
                logger.warning("Symlink loop detected at %s", current_path)
                return None
            seen.add(current_path)

            if not self.is_symlink(current_path):
                break

            target = self._raw_readlink(current_path)
            if target is None:
                return None

            if os.path.isabs(target):
                current_path = target
            else:
                current_path = os.path.normpath(
                    os.path.join(os.path.dirname(current_path), target)
                )

        return current_path

    @contextmanager
    def open_sqlite(self, path: str) -> Iterator[sqlite3.Connection]:
        """Opens a read-only SQLite database connection within the target root."""
        rpath = self.resolve_path(path)
        data: bytes | None = None
        try:
            conn = sqlite3.connect(f"file:{rpath}?mode=ro", uri=True)
        except sqlite3.OperationalError:
            if not self.path_exists(path):
                raise
            # Restricted SQLite DBs (e.g. mode-0600 RPM/DNF DBs) fail direct open;
            # fall back to an in-memory copy (reads main DB only, skipping WAL sidecars).
            data = self.read_file_bytes(path)
            if data is None:
                raise
            conn = sqlite3.connect(":memory:")
        try:
            if data is not None:
                conn.deserialize(data)
            yield conn
        finally:
            conn.close()
