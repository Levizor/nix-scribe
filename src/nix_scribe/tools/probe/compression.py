from __future__ import annotations

import bz2
import gzip
import io
import lzma
import shutil
import subprocess


def decompress_zstd(data: bytes) -> bytes:
    """Decompresses zstd-compressed bytes using stdlib, zstandard, or the zstd CLI."""
    try:
        from compression import zstd as stdlib_zstd  # type: ignore[import-not-found]

        return stdlib_zstd.decompress(data)
    except ImportError:
        pass

    try:
        import zstandard  # type: ignore[import-not-found]

        dctx = zstandard.ZstdDecompressor()
        with dctx.stream_reader(io.BytesIO(data)) as reader:
            return reader.read()
    except ImportError:
        pass

    zstd_bin = shutil.which("zstd")
    if zstd_bin is None:
        raise RuntimeError(
            "zstd decompression requires Python 3.14+, the 'zstandard' package, "
            "or the 'zstd' binary in PATH"
        )
    proc = subprocess.run(
        [zstd_bin, "-dc"],
        input=data,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"zstd decompression failed: {err}")
    return proc.stdout


def detect_compression_from_magic(data: bytes) -> str:
    if data.startswith(b"\x28\xb5\x2f\xfd"):
        return "zstd"
    if data.startswith(b"\xfd7zXZ\x00"):
        return "xz"
    if data.startswith(b"\x1f\x8b"):
        return "gzip"
    if data.startswith(b"BZh"):
        return "bzip2"
    return "none"


def compression_from_name(name: str) -> str:
    lower = name.lower()
    if lower.endswith(".zst") or lower.endswith(".zstd"):
        return "zstd"
    if lower.endswith(".xz") or lower.endswith(".lzma"):
        return "xz"
    if lower.endswith(".gz"):
        return "gzip"
    if lower.endswith(".bz2"):
        return "bzip2"
    return ""


def decompress_payload(data: bytes, compression: str | None = None) -> bytes:
    """Decompresses archive bytes according to the named codec or magic bytes."""
    codec = (compression or "").lower().strip()
    if not codec:
        codec = detect_compression_from_magic(data)
    if codec in ("none", ""):
        return data
    if codec in ("gzip", "gz"):
        return gzip.decompress(data)
    if codec in ("xz", "lzma"):
        return lzma.decompress(data)
    if codec in ("bzip2", "bz2"):
        return bz2.decompress(data)
    if codec in ("zstd", "zst"):
        return decompress_zstd(data)
    raise ValueError(f"Unsupported compression format: {codec}")
