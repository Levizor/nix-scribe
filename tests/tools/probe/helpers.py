from __future__ import annotations

import gzip
import io
import lzma
import sqlite3
import stat
import struct
import tarfile
from pathlib import Path
from typing import Any

from nix_scribe.tools.probe.archives import (
    RPM_HEADER_MAGIC,
    RPM_LEAD_MAGIC,
    RPM_TYPE_INT32,
    RPM_TYPE_STRING,
    RPM_TYPE_STRING_ARRAY,
    RPMFILE_GHOST,
    RPMTAG_BASENAMES,
    RPMTAG_DIRINDEXES,
    RPMTAG_DIRNAMES,
    RPMTAG_FILEFLAGS,
    RPMTAG_PAYLOADCOMPRESSOR,
    RPMTAG_POSTIN,
    RPMTAG_REQUIRENAME,
)


def build_tar(entries: dict[str, bytes | None | tuple[str, str]]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tf:
        for path, val in entries.items():
            info = tarfile.TarInfo(name=path)
            if val is None:
                info.type = tarfile.DIRTYPE
                info.mode = 0o755
                tf.addfile(info)
            elif isinstance(val, tuple) and val[0] == "symlink":
                info.type = tarfile.SYMTYPE
                info.linkname = val[1]
                info.mode = 0o777
                tf.addfile(info)
            elif isinstance(val, tuple) and val[0] == "hardlink":
                info.type = tarfile.LNKTYPE
                info.linkname = val[1]
                info.mode = 0o755
                tf.addfile(info)
            else:
                assert isinstance(val, bytes)
                info.type = tarfile.REGTYPE
                info.mode = 0o644
                info.size = len(val)
                tf.addfile(info, io.BytesIO(val))
    return buf.getvalue()


def build_ar(members: list[tuple[str, bytes]]) -> bytes:
    out = bytearray(b"!<arch>\n")
    for name, body in members:
        header = (
            f"{name:<16}{0:<12}{0:<6}{0:<6}{'100644':<8}{len(body):<10}`\n"
        ).encode("ascii")
        assert len(header) == 60
        out.extend(header)
        out.extend(body)
        if len(body) % 2 == 1:
            out.append(ord("\n"))
    return bytes(out)


def build_deb(
    data_entries: dict[str, bytes | None | tuple[str, str]],
    *,
    control_text: str = "Package: demo\nVersion: 1.0\n",
    postinst: str | None = None,
) -> bytes:
    control_entries: dict[str, bytes | None | tuple[str, str]] = {
        "./control": control_text.encode("utf-8")
    }
    if postinst is not None:
        control_entries["./postinst"] = postinst.encode("utf-8")
    control_xz = lzma.compress(build_tar(control_entries))
    data_xz = lzma.compress(build_tar(data_entries))
    return build_ar(
        [
            ("debian-binary", b"2.0\n"),
            ("control.tar.xz", control_xz),
            ("data.tar.xz", data_xz),
        ]
    )


def build_arch_pkg(
    entries: dict[str, bytes | None | tuple[str, str]],
    *,
    pkginfo: str = "pkgname = demo\npkgver = 1.0-1\n",
    install_script: str | None = None,
) -> bytes:
    all_entries = dict(entries)
    all_entries[".PKGINFO"] = pkginfo.encode("utf-8")
    all_entries[".BUILDINFO"] = b"format = 2\n"
    if install_script is not None:
        all_entries[".INSTALL"] = install_script.encode("utf-8")
    return lzma.compress(build_tar(all_entries))


def _build_rpm_header(tags: list[tuple[int, int, Any]]) -> bytes:
    entries = bytearray()
    store = bytearray()
    for tag, dtype, val in tags:
        if dtype == RPM_TYPE_STRING:
            offset = len(store)
            store.extend(val.encode("utf-8") + b"\x00")
            count = 1
        elif dtype == RPM_TYPE_STRING_ARRAY:
            offset = len(store)
            for item in val:
                store.extend(item.encode("utf-8") + b"\x00")
            count = len(val)
        elif dtype == RPM_TYPE_INT32:
            while len(store) % 4 != 0:
                store.append(0)
            offset = len(store)
            for num in val:
                store.extend(struct.pack(">I", num))
            count = len(val)
        else:
            raise ValueError(f"Unsupported test RPM type {dtype}")
        entries.extend(struct.pack(">IIII", tag, dtype, offset, count))
    return (
        RPM_HEADER_MAGIC
        + struct.pack(">II", len(tags), len(store))
        + bytes(entries)
        + bytes(store)
    )


def build_newc_cpio(entries: dict[str, bytes | None | tuple[str, str]]) -> bytes:
    out = bytearray()

    def _add(name: str, mode: int, data: bytes) -> None:
        name_bytes = name.encode("utf-8") + b"\x00"
        header = (
            "070701"
            f"{0:08x}"
            f"{mode:08x}"
            f"{0:08x}"
            f"{0:08x}"
            f"{1:08x}"
            f"{0:08x}"
            f"{len(data):08x}"
            f"{0:08x}"
            f"{0:08x}"
            f"{0:08x}"
            f"{0:08x}"
            f"{len(name_bytes):08x}"
            f"{0:08x}"
        ).encode("ascii")
        assert len(header) == 110
        out.extend(header)
        out.extend(name_bytes)
        while len(out) % 4 != 0:
            out.append(0)
        out.extend(data)
        while len(out) % 4 != 0:
            out.append(0)

    for path, val in entries.items():
        if val is None:
            _add(path, stat.S_IFDIR | 0o755, b"")
        elif isinstance(val, tuple) and val[0] == "symlink":
            _add(path, stat.S_IFLNK | 0o777, val[1].encode("utf-8"))
        else:
            assert isinstance(val, bytes)
            _add(path, stat.S_IFREG | 0o644, val)

    _add("TRAILER!!!", 0, b"")
    return bytes(out)


def build_rpm(
    entries: dict[str, bytes | None | tuple[str, str]],
    *,
    postin: str | None = None,
    requires: list[str] | None = None,
    ghost_files: list[str] | None = None,
) -> bytes:
    lead = RPM_LEAD_MAGIC + b"\x00" * 92
    sig_header = _build_rpm_header([])
    sig_pad = b"\x00" * ((8 - (len(sig_header) % 8)) % 8)

    tags: list[tuple[int, int, Any]] = [
        (RPMTAG_PAYLOADCOMPRESSOR, RPM_TYPE_STRING, "gzip")
    ]
    if postin is not None:
        tags.append((RPMTAG_POSTIN, RPM_TYPE_STRING, postin))
    if requires:
        tags.append((RPMTAG_REQUIRENAME, RPM_TYPE_STRING_ARRAY, requires))
    if ghost_files:
        dirnames: list[str] = []
        dirindexes: list[int] = []
        basenames: list[str] = []
        flags: list[int] = []
        for gpath in ghost_files:
            parent = str(Path(gpath).parent)
            if not parent.endswith("/"):
                parent += "/"
            if parent not in dirnames:
                dirnames.append(parent)
            dirindexes.append(dirnames.index(parent))
            basenames.append(Path(gpath).name)
            flags.append(RPMFILE_GHOST)
        tags.append((RPMTAG_DIRNAMES, RPM_TYPE_STRING_ARRAY, dirnames))
        tags.append((RPMTAG_BASENAMES, RPM_TYPE_STRING_ARRAY, basenames))
        tags.append((RPMTAG_DIRINDEXES, RPM_TYPE_INT32, dirindexes))
        tags.append((RPMTAG_FILEFLAGS, RPM_TYPE_INT32, flags))

    main_header = _build_rpm_header(tags)
    payload = gzip.compress(build_newc_cpio(entries))
    return lead + sig_header + sig_pad + main_header + payload


def build_fedora_primary_sqlite(
    rows: list[tuple[str, str, str, str, str, str | None]],
) -> bytes:
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE packages ("
        "name TEXT, arch TEXT, version TEXT, release TEXT, "
        "location_href TEXT, rpm_sourcerpm TEXT)"
    )
    conn.executemany(
        "INSERT INTO packages VALUES (?, ?, ?, ?, ?, ?)",
        rows,
    )
    conn.commit()
    raw = conn.serialize()
    conn.close()
    return raw
