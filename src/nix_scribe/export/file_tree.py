from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path, PurePosixPath

from nix_scribe.lib.asset import Asset


class FileTree:
    """Pure in-memory mapping of relative output file paths to text or binary contents."""

    def __init__(self, files: dict[Path | str, str | bytes] | None = None) -> None:
        self._files: dict[Path, str | bytes] = {}
        if files:
            for path, content in files.items():
                self.add(path, content)

    @staticmethod
    def _normalize_path(relative_path: Path | str) -> Path:
        """Normalizes a relative path and rejects absolute or escaping paths.

        Examples:
            './modules/net.nix' -> Path('modules/net.nix')
            '../escape.nix'     -> raises ValueError
        """
        raw = str(relative_path).replace("\\", "/")
        posix = PurePosixPath(raw)
        if posix.is_absolute():
            raise ValueError(f"FileTree paths must be relative: {relative_path}")

        parts: list[str] = []
        for part in posix.parts:
            if part in ("", "."):
                continue
            if part == "..":
                raise ValueError(
                    f"FileTree path must not escape output root: {relative_path}"
                )
            parts.append(part)

        if not parts:
            raise ValueError(f"FileTree path must not be empty: {relative_path}")

        return Path(*parts)

    def add(self, relative_path: Path | str, content: str | bytes) -> Path:
        rel = self._normalize_path(relative_path)
        self._files[rel] = content
        return rel

    def add_asset(self, asset: Asset, directory: Path | str = Path(".")) -> Path:
        """Add an asset file, raising ValueError if different content already occupies the path."""
        target = self._normalize_path(Path(directory) / asset.target_filename)
        if target in self._files and self._files[target] != asset.content:
            raise ValueError(
                f"Asset path collides with an existing file in FileTree: {target}"
            )
        self._files[target] = asset.content
        return target

    def merge(self, other: FileTree) -> None:
        for path, content in other._files.items():
            self._files[path] = content

    def get(self, relative_path: Path | str) -> str | bytes | None:
        return self._files.get(self._normalize_path(relative_path))

    def items(self) -> list[tuple[Path, str | bytes]]:
        return [(p, self._files[p]) for p in sorted(self._files)]

    def write(self, output_dir: Path) -> list[Path]:
        """Idempotently writes all files to output_dir and returns sorted written paths."""
        output_dir.mkdir(parents=True, exist_ok=True)
        written: list[Path] = []
        for rel_path in sorted(self._files):
            dst = output_dir / rel_path
            dst.parent.mkdir(parents=True, exist_ok=True)
            content = self._files[rel_path]
            if isinstance(content, bytes):
                dst.write_bytes(content)
            else:
                dst.write_text(content, encoding="utf-8")
            written.append(dst)
        return written

    def __getitem__(self, relative_path: Path | str) -> str | bytes:
        return self._files[self._normalize_path(relative_path)]

    def __contains__(self, relative_path: object) -> bool:
        if not isinstance(relative_path, (Path, str)):
            return False
        try:
            return self._normalize_path(relative_path) in self._files
        except ValueError:
            return False

    def __len__(self) -> int:
        return len(self._files)

    def __iter__(self) -> Iterator[Path]:
        return iter(sorted(self._files))

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, FileTree):
            return NotImplemented
        return self._files == other._files
