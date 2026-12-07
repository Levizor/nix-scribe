from __future__ import annotations

import io
import os
import re
import stat
import struct
import tarfile
from typing import Any

from nix_scribe.tools.probe.compression import compression_from_name, decompress_payload
from nix_scribe.tools.probe.models import ArchiveContents

ARCH_METADATA_FILES: frozenset[str] = frozenset(
    {".BUILDINFO", ".INSTALL", ".MTREE", ".PKGINFO"}
)

RPM_LEAD_MAGIC = b"\xed\xab\xee\xdb"
RPM_HEADER_MAGIC = b"\x8e\xad\xe8\x01\x00\x00\x00\x00"
RPMTAG_POSTIN = 1024
RPMTAG_FILEFLAGS = 1037
RPMTAG_REQUIRENAME = 1049
RPMTAG_DIRINDEXES = 1116
RPMTAG_BASENAMES = 1117
RPMTAG_DIRNAMES = 1118
RPMTAG_PAYLOADCOMPRESSOR = 1125
RPMFILE_GHOST = 1 << 6

RPM_TYPE_INT32 = 4
RPM_TYPE_STRING = 6
RPM_TYPE_STRING_ARRAY = 8


def normalize_archive_path(raw: str) -> str:
    """Normalizes an archive member path into a clean absolute Unix path."""
    cleaned = raw.strip()
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    if cleaned in ("", "."):
        return "/"
    if not cleaned.startswith("/"):
        cleaned = "/" + cleaned
    cleaned = re.sub(r"/+", "/", cleaned)
    if len(cleaned) > 1 and cleaned.endswith("/"):
        cleaned = cleaned.rstrip("/")
    return cleaned


def strip_tar_prefix(name: str) -> str:
    """Strips leading './' and '/' prefixes without corrupting dotfile names."""
    cleaned = name
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned.lstrip("/")


def _read_tar_into_contents(
    tar_bytes: bytes,
    contents: ArchiveContents,
    *,
    skip_root_dotfiles: bool = False,
) -> dict[str, bytes]:
    metadata_files: dict[str, bytes] = {}
    hardlinks: list[tuple[str, str]] = []
    with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:") as tf:
        for member in tf.getmembers():
            raw_name = strip_tar_prefix(member.name)
            if (
                skip_root_dotfiles
                and "/" not in raw_name
                and raw_name in ARCH_METADATA_FILES
            ):
                if member.isfile():
                    extracted = tf.extractfile(member)
                    if extracted is not None:
                        metadata_files[raw_name] = extracted.read()
                continue

            path = normalize_archive_path(member.name)
            if path == "/":
                continue
            if member.isdir():
                contents.dirs.append(path)
            elif member.issym():
                contents.symlinks[path] = member.linkname
            elif member.islnk():
                hardlinks.append((path, normalize_archive_path(member.linkname)))
            elif member.isfile():
                extracted = tf.extractfile(member)
                if extracted is not None:
                    contents.files[path] = extracted.read()

    for link_path, target_path in hardlinks:
        if target_path in contents.files:
            contents.files[link_path] = contents.files[target_path]
        else:
            contents.declared_paths.append(link_path)

    return metadata_files


def _parse_ar_archive(data: bytes) -> dict[str, bytes]:
    if not data.startswith(b"!<arch>\n"):
        raise ValueError("Invalid .deb archive: missing ar magic header")
    members: dict[str, bytes] = {}
    pos = 8
    total = len(data)
    while pos + 60 <= total:
        header = data[pos : pos + 60]
        if header[58:60] != b"`\n":
            raise ValueError(f"Invalid ar member header at offset {pos}")
        raw_name = header[0:16].decode("ascii", errors="replace").strip()
        raw_size = header[48:58].decode("ascii", errors="replace").strip()
        size = int(raw_size)
        body_start = pos + 60
        body_end = body_start + size
        if body_end > total:
            raise ValueError(f"Truncated ar member '{raw_name}'")
        members[raw_name.rstrip("/")] = data[body_start:body_end]
        pos = body_end + (size % 2)
    return members


def _parse_deb_depends(control_text: str) -> list[str]:
    fields: dict[str, str] = {}
    current_key: str | None = None
    for line in control_text.splitlines():
        if not line.strip():
            continue
        if line[0] in (" ", "\t") and current_key is not None:
            fields[current_key] += " " + line.strip()
        elif ":" in line:
            key, val = line.split(":", 1)
            current_key = key.strip().lower()
            fields[current_key] = val.strip()

    deps: list[str] = []
    seen: set[str] = set()
    for field_name in ("pre-depends", "depends"):
        raw = fields.get(field_name, "")
        if not raw:
            continue
        for entry in raw.split(","):
            for alt in entry.split("|"):
                token = alt.strip()
                if not token:
                    continue
                pkg_name = token.split("(", 1)[0].split(":", 1)[0].strip()
                if pkg_name and pkg_name not in seen:
                    seen.add(pkg_name)
                    deps.append(pkg_name)
    return deps


def parse_deb_archive(data: bytes) -> ArchiveContents:
    """Parses a Debian/Ubuntu .deb archive without executing any scripts."""
    members = _parse_ar_archive(data)
    contents = ArchiveContents()

    control_member = next(
        (name for name in members if name.startswith("control.tar")), None
    )
    if control_member is not None:
        control_tar = decompress_payload(
            members[control_member], compression_from_name(control_member)
        )
        with tarfile.open(fileobj=io.BytesIO(control_tar), mode="r:") as tf:
            for member in tf.getmembers():
                if not member.isfile():
                    continue
                base = os.path.basename(member.name)
                extracted = tf.extractfile(member)
                if extracted is None:
                    continue
                if base == "postinst":
                    contents.install_script = extracted.read().decode(
                        "utf-8", errors="replace"
                    )
                elif base == "control":
                    control_text = extracted.read().decode("utf-8", errors="replace")
                    contents.depends = _parse_deb_depends(control_text)

    data_member = next((name for name in members if name.startswith("data.tar")), None)
    if data_member is None:
        raise ValueError("Invalid .deb archive: missing data.tar member")
    data_tar = decompress_payload(
        members[data_member], compression_from_name(data_member)
    )
    _read_tar_into_contents(data_tar, contents)
    return contents


def _parse_arch_pkginfo_depends(pkginfo_text: str) -> list[str]:
    deps: list[str] = []
    seen: set[str] = set()
    for line in pkginfo_text.splitlines():
        if not line.startswith("depend ="):
            continue
        raw = line.split("=", 1)[1].strip()
        pkg_name = re.split(r"[<>=:]", raw, maxsplit=1)[0].strip()
        if pkg_name and pkg_name not in seen:
            seen.add(pkg_name)
            deps.append(pkg_name)
    return deps


def parse_arch_archive(
    data: bytes, filename: str = "package.pkg.tar.zst"
) -> ArchiveContents:
    """Parses an Arch Linux .pkg.tar.* archive."""
    tar_bytes = decompress_payload(data, compression_from_name(filename))
    contents = ArchiveContents()
    meta = _read_tar_into_contents(tar_bytes, contents, skip_root_dotfiles=True)
    if ".INSTALL" in meta:
        contents.install_script = meta[".INSTALL"].decode("utf-8", errors="replace")
    if ".PKGINFO" in meta:
        pkginfo_text = meta[".PKGINFO"].decode("utf-8", errors="replace")
        contents.depends = _parse_arch_pkginfo_depends(pkginfo_text)
    return contents


def _parse_rpm_header(data: bytes, offset: int) -> tuple[dict[int, Any], int]:
    if offset + 16 > len(data):
        raise ValueError(f"Truncated RPM header at offset {offset}")
    if data[offset : offset + 8] != RPM_HEADER_MAGIC:
        raise ValueError(f"Invalid RPM header magic at offset {offset}")
    nindex, hsize = struct.unpack(">II", data[offset + 8 : offset + 16])
    entries_start = offset + 16
    store_start = entries_start + nindex * 16
    store_end = store_start + hsize
    if store_end > len(data):
        raise ValueError("Truncated RPM header")
    store = data[store_start:store_end]

    tags: dict[int, Any] = {}
    for i in range(nindex):
        entry_off = entries_start + i * 16
        tag, dtype, val_off, count = struct.unpack(
            ">IIII", data[entry_off : entry_off + 16]
        )
        if dtype == RPM_TYPE_STRING:
            end = store.find(b"\x00", val_off)
            if end != -1:
                tags[tag] = store[val_off:end].decode("utf-8", errors="replace")
        elif dtype == RPM_TYPE_STRING_ARRAY:
            items: list[str] = []
            cur = val_off
            for _ in range(count):
                end = store.find(b"\x00", cur)
                if end == -1:
                    break
                items.append(store[cur:end].decode("utf-8", errors="replace"))
                cur = end + 1
            tags[tag] = items
        elif dtype == RPM_TYPE_INT32:
            if val_off + count * 4 <= len(store):
                tags[tag] = list(
                    struct.unpack(f">{count}I", store[val_off : val_off + count * 4])
                )
    return tags, store_end


def _filter_rpm_requires(raw_requires: list[str]) -> list[str]:
    deps: list[str] = []
    seen: set[str] = set()
    for req in raw_requires:
        token = req.strip()
        if not token:
            continue
        if (
            token.startswith("rpmlib(")
            or token.startswith("config(")
            or token.startswith("rtld(")
            or token.startswith("/")
            or ".so" in token
            or "(" in token
        ):
            continue
        if token not in seen:
            seen.add(token)
            deps.append(token)
    return deps


def _parse_newc_cpio(data: bytes, contents: ArchiveContents) -> None:
    pos = 0
    total = len(data)
    while pos + 110 <= total:
        magic = data[pos : pos + 6]
        if magic not in (b"070701", b"070702"):
            raise ValueError(f"Invalid CPIO newc magic {magic!r} at offset {pos}")
        mode = int(data[pos + 14 : pos + 22], 16)
        filesize = int(data[pos + 54 : pos + 62], 16)
        namesize = int(data[pos + 94 : pos + 102], 16)

        name_start = pos + 110
        name_end = name_start + namesize
        if name_end > total:
            raise ValueError("Truncated CPIO filename")
        raw_name = (
            data[name_start:name_end].rstrip(b"\x00").decode("utf-8", errors="replace")
        )
        data_start = (name_end + 3) & ~3
        data_end = data_start + filesize
        if data_end > total:
            raise ValueError(f"Truncated CPIO payload for '{raw_name}'")
        if raw_name == "TRAILER!!!":
            break

        path = normalize_archive_path(raw_name)
        file_bytes = data[data_start:data_end]
        if path != "/":
            file_type = stat.S_IFMT(mode)
            if file_type == stat.S_IFDIR:
                contents.dirs.append(path)
            elif file_type == stat.S_IFLNK:
                contents.symlinks[path] = file_bytes.decode("utf-8", errors="replace")
            elif file_type == stat.S_IFREG:
                contents.files[path] = file_bytes

        pos = (data_end + 3) & ~3


def parse_rpm_archive(data: bytes) -> ArchiveContents:
    """Parses a Fedora/RPM .rpm archive header and CPIO payload."""
    if len(data) < 96 or not data.startswith(RPM_LEAD_MAGIC):
        raise ValueError("Invalid .rpm archive: missing RPM lead magic")

    _, sig_end = _parse_rpm_header(data, 96)
    header_offset = (sig_end + 7) & ~7
    tags, payload_offset = _parse_rpm_header(data, header_offset)

    contents = ArchiveContents()
    postin = tags.get(RPMTAG_POSTIN)
    if isinstance(postin, str) and postin.strip():
        contents.install_script = postin

    requires = tags.get(RPMTAG_REQUIRENAME)
    if isinstance(requires, list):
        contents.depends = _filter_rpm_requires(requires)

    dirnames = tags.get(RPMTAG_DIRNAMES)
    basenames = tags.get(RPMTAG_BASENAMES)
    dirindexes = tags.get(RPMTAG_DIRINDEXES)
    fileflags = tags.get(RPMTAG_FILEFLAGS)
    if (
        isinstance(dirnames, list)
        and isinstance(basenames, list)
        and isinstance(dirindexes, list)
        and isinstance(fileflags, list)
    ):
        for base, dir_idx, flags in zip(basenames, dirindexes, fileflags, strict=False):
            if (flags & RPMFILE_GHOST) and 0 <= dir_idx < len(dirnames):
                full_path = normalize_archive_path(f"{dirnames[dir_idx]}{base}")
                contents.ghost_files.append(full_path)

    compressor = tags.get(RPMTAG_PAYLOADCOMPRESSOR)
    payload_bytes = decompress_payload(
        data[payload_offset:],
        compressor if isinstance(compressor, str) else None,
    )
    _parse_newc_cpio(payload_bytes, contents)
    return contents
