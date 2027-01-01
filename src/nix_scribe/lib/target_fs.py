"""Strict filesystem facade and sudo elevation layer anchored to a target root.

``TargetFS`` is the low-level filesystem base used directly via ``context.strict``
and inherited by best-effort ``SystemContext``. Missing paths return ``False``,
``None``, or ``[]`` because optional distro-specific files are absent in normal
scans; only permission failures raise ``PermissionError`` (with ``filename`` set
to the guest path). This keeps absent-vs-denied unambiguous without forcing
strict callers to wrap every probe in ``except FileNotFoundError``.

All privileged fallbacks funnel through ``TargetFS._with_sudo()``, which handles
optional single-shot lazy elevation via a shared ``_SudoState`` holder.
"""

from __future__ import annotations

import errno
import fnmatch
import logging
import os
import posixpath
import re
import shutil
import sqlite3
import stat as stat_module
import subprocess
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, TypeVar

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


class _CommandError(RuntimeError):
    """Internal error raised when a privileged helper subprocess fails."""

    def __init__(self, stderr: str, *, returncode: int | None = None) -> None:
        self.stderr = stderr.strip()
        self.returncode = returncode
        msg = f"Command failed: {self.stderr}" if self.stderr else "Command failed"
        super().__init__(msg)


def verify_sudo() -> bool:
    """Verifies sudo access via passwordless probe, falling back to interactive ``sudo -v``.

    Probes ``sudo -n true`` first because cloud images with ``NOPASSWD:ALL`` and
    a locked account password reject ``sudo -v``. After interactive ``sudo -v``,
    re-runs ``sudo -n true`` to reject setups like ``timestamp_timeout=0`` where
    subsequent non-interactive ``sudo -n`` reads would fail.
    """

    def _probe_non_interactive() -> bool:
        subprocess.run(["sudo", "-n", "true"], check=True, capture_output=True)
        return True

    try:
        return _probe_non_interactive()
    except FileNotFoundError:
        logger.debug("sudo binary not found")
        return False
    except subprocess.CalledProcessError:
        pass

    try:
        subprocess.run(["sudo", "-v"], check=True)
        return _probe_non_interactive()
    except (subprocess.CalledProcessError, FileNotFoundError):
        logger.debug("Sudo verification failed")
        return False


@dataclass
class _SudoState:
    """Mutable sudo elevation state shared by reference between SystemContext and context.strict.

    Sharing one holder ensures lazy elevation or a user decline triggered through
    either view takes effect immediately across both views for the rest of the scan.
    """

    use_sudo: bool = False
    on_sudo_needed: Callable[[str], bool] | None = None
    declined: bool = False


class TargetFS:
    """Strict filesystem facade anchored to a target root directory.

    Missing paths return ``False`` / ``None`` / ``[]``. On ``PermissionError``,
    falls back to ``sudo -n`` when ``use_sudo=True`` (or after ``on_sudo_needed``
    grants elevation once lazily) and raises ``PermissionError`` (with
    ``filename`` set to the guest path) otherwise.
    """

    def __init__(
        self,
        root: Path,
        use_sudo: bool = False,
        *,
        on_sudo_needed: Callable[[str], bool] | None = None,
        _sudo_state: _SudoState | None = None,
    ) -> None:
        self.root = root
        self._sudo = (
            _sudo_state
            if _sudo_state is not None
            else _SudoState(use_sudo=use_sudo, on_sudo_needed=on_sudo_needed)
        )

    @property
    def use_sudo(self) -> bool:
        return self._sudo.use_sudo

    @use_sudo.setter
    def use_sudo(self, value: bool) -> None:
        self._sudo.use_sudo = value

    def _ensure_sudo(self, path: str) -> bool:
        """Grants or denies sudo elevation at most once per scan.

        Invokes ``on_sudo_needed(path)`` on the first ``PermissionError`` when
        sudo is not already active. Acceptance flips ``use_sudo`` so the failing
        read retries immediately; decline latches ``declined`` so subsequent
        reads fail directly without re-prompting.
        """
        if self._sudo.use_sudo:
            return True
        if self._sudo.declined or self._sudo.on_sudo_needed is None:
            return False
        if self._sudo.on_sudo_needed(path):
            self._sudo.use_sudo = True
            return True
        self._sudo.declined = True
        return False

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

    def _with_sudo(
        self,
        path: str,
        unprivileged: Callable[[], T],
        privileged: Callable[[], T],
        *,
        missing_check_flag: str | None = None,
        rpath: Path | None = None,
    ) -> T:
        """Runs an unprivileged filesystem call with single-shot sudo fallback.

        All privileged-capable TargetFS primitives route through this gate so
        lazy elevation, ``sudo -n`` retries, and ``PermissionError`` normalization
        stay in one place. When ``privileged`` fails and ``missing_check_flag`` is
        set, probes ``sudo -n test`` so a missing file inside a restricted parent
        directory raises ``FileNotFoundError`` instead of a false permission denial.
        """
        try:
            return unprivileged()
        except PermissionError as exc:
            if self._ensure_sudo(path):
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
                    raise PermissionError(
                        errno.EACCES, f"Privileged access failed for {path}", path
                    ) from priv_exc

            logger.debug("Permission denied accessing %s without elevation", path)
            raise PermissionError(
                errno.EACCES, f"Permission denied accessing {path}", path
            ) from exc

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
            return self._with_sudo(
                str(path),
                unprivileged=lambda: unprivileged(rpath),
                privileged=lambda: self._privileged_test(rpath, sudo_flag),
            )
        except (FileNotFoundError, NotADirectoryError):
            return False
        except PermissionError:
            raise
        except OSError as e:
            if e.errno == errno.ELOOP:
                return False
            raise

    def path_exists(self, path: str | Path) -> bool:
        return self._check_path(path, lambda p: p.stat() is not None, "-e")

    def is_symlink(self, path: str | Path) -> bool:
        # Use lstat directly rather than Path.is_symlink(), which swallows
        # PermissionError on unreadable parent directories and hides denials.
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
        """Performs an unprivileged stat without sudo fallback, raising PermissionError when denied."""
        try:
            resolved = self.resolve_path(path)
            return resolved.stat()
        except PermissionError as exc:
            raise PermissionError(
                errno.EACCES, f"Permission denied accessing {path}", path
            ) from exc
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

    def read_optional_file(self, path: str) -> str | None:
        """Returns file contents if path is a readable regular file, else None."""
        if not self.is_file(path):
            return None
        return self.read_file(path)

    def read_file(self, path: str) -> str | None:
        try:
            rpath = self.resolve_path(path)
            return self._with_sudo(
                path,
                unprivileged=lambda: rpath.read_text(encoding="utf-8"),
                privileged=lambda: self._run_command(
                    ["sudo", "-n", "cat", str(rpath)], text=True
                ).stdout,
                missing_check_flag="-f",
                rpath=rpath,
            )
        except FileNotFoundError:
            return None
        except PermissionError:
            raise
        except (OSError, UnicodeDecodeError, RuntimeError) as e:
            logger.warning("Failed to read %s: %s", path, e)
            return None

    def read_file_bytes(self, path: str) -> bytes | None:
        try:
            rpath = self.resolve_path(path)
            return self._with_sudo(
                path,
                unprivileged=lambda: rpath.read_bytes(),
                privileged=lambda: self._run_command(
                    ["sudo", "-n", "cat", str(rpath)]
                ).stdout,
                missing_check_flag="-f",
                rpath=rpath,
            )
        except FileNotFoundError:
            return None
        except PermissionError:
            raise
        except (OSError, RuntimeError) as e:
            logger.warning("Failed to read %s: %s", path, e)
            return None

    def list_directory(self, path: str, full_paths: bool = False) -> list[str]:
        try:
            rpath = self.resolve_path(path)
            entries = self._with_sudo(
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
        except (FileNotFoundError, NotADirectoryError, RuntimeError):
            return []
        except PermissionError:
            raise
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
            return self._with_sudo(
                path,
                unprivileged=lambda: os.readlink(rpath),
                privileged=lambda: self._run_command(
                    ["sudo", "-n", "readlink", str(rpath)], text=True
                ).stdout.rstrip("\r\n"),
                missing_check_flag="-h",
                rpath=rpath,
            )
        except PermissionError:
            raise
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
