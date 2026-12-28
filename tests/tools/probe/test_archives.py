from __future__ import annotations

import builtins
import bz2
import gzip
import lzma
import subprocess
from types import SimpleNamespace
from typing import Any

import pytest
from nix_scribe_tools.probe import compression
from nix_scribe_tools.probe.analyzer import analyze_archive, extract_systemd_aliases
from nix_scribe_tools.probe.archives import (
    RPM_LEAD_MAGIC,
    normalize_archive_path,
    parse_arch_archive,
    parse_deb_archive,
    parse_rpm_archive,
)
from nix_scribe_tools.probe.cli import format_probe_text
from nix_scribe_tools.probe.compression import (
    compression_from_name,
    decompress_payload,
    decompress_zstd,
    detect_compression_from_magic,
)
from nix_scribe_tools.probe.models import ArchiveContents, ProbeReport

from tests.tools.probe.helpers import build_ar, build_arch_pkg, build_deb, build_rpm


def test_compression_codecs_and_magic_detection() -> None:
    payload = b"hello nix-scribe probe!"
    gz = gzip.compress(payload)
    xz = lzma.compress(payload)
    bz = bz2.compress(payload)

    assert detect_compression_from_magic(gz) == "gzip"
    assert detect_compression_from_magic(xz) == "xz"
    assert detect_compression_from_magic(bz) == "bzip2"
    assert detect_compression_from_magic(b"\x28\xb5\x2f\xfdrest") == "zstd"
    assert detect_compression_from_magic(payload) == "none"

    assert decompress_payload(gz) == payload
    assert decompress_payload(xz) == payload
    assert decompress_payload(bz) == payload
    assert decompress_payload(payload, "none") == payload

    assert compression_from_name("foo.tar.zst") == "zstd"
    assert compression_from_name("foo.tar.xz") == "xz"
    assert compression_from_name("foo.tar.gz") == "gzip"
    assert compression_from_name("foo.tar.bz2") == "bzip2"
    assert compression_from_name("foo.tar") == ""

    with pytest.raises(ValueError, match="Unsupported compression"):
        decompress_payload(payload, "lz4")


def test_decompress_zstd_cli_fallback_and_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real_import = builtins.__import__

    def no_zstd_import(name: str, *args: Any, **kwargs: Any) -> Any:
        if name in ("compression", "zstandard"):
            raise ImportError(name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_zstd_import)
    monkeypatch.setattr(compression.shutil, "which", lambda _name: None)
    with pytest.raises(RuntimeError, match="zstd decompression requires"):
        decompress_zstd(b"fake")

    monkeypatch.setattr(compression.shutil, "which", lambda _name: "/usr/bin/zstd")
    monkeypatch.setattr(
        compression.subprocess,
        "run",
        lambda *a, **kw: SimpleNamespace(returncode=0, stdout=b"ok", stderr=b""),
    )
    assert decompress_zstd(b"fake") == b"ok"

    monkeypatch.setattr(
        compression.subprocess,
        "run",
        lambda *a, **kw: subprocess.CompletedProcess(
            args=["zstd"], returncode=1, stdout=b"", stderr=b"corrupt frame"
        ),
    )
    with pytest.raises(RuntimeError, match="corrupt frame"):
        decompress_zstd(b"fake")


def test_normalize_archive_path_edge_cases() -> None:
    assert normalize_archive_path("") == "/"
    assert normalize_archive_path(".") == "/"
    assert normalize_archive_path("./") == "/"
    assert normalize_archive_path("././etc//chrony.conf/") == "/etc/chrony.conf"
    assert normalize_archive_path("usr/bin/chronyd") == "/usr/bin/chronyd"


def test_extract_systemd_aliases() -> None:
    unit = """\
[Unit]
Description=Chrony
Alias=ignored-outside-install.service

[Install]
WantedBy=multi-user.target
# Alias=commented.service
Alias=chronyd.service ntp.service
Alias=chronyd.service time-sync.service
"""
    assert extract_systemd_aliases(unit) == [
        "chronyd.service",
        "ntp.service",
        "time-sync.service",
    ]


def test_parse_deb_archive_filters_paths_hints_and_previews() -> None:
    deb = build_deb(
        {
            "./etc": None,
            "./etc/chrony": None,
            "./etc/chrony/conf.d": None,
            "./etc/chrony/conf.d/README": b"line1\nline2\nline3\nline4\n",
            "./etc/chrony/binary.dat": b"\x00\x01\x02binary",
            "./usr/lib/systemd/system/chrony.service": (
                b"[Install]\nAlias=chronyd.service\n"
            ),
            "./usr/lib/systemd/system/multi-user.target.wants/chrony.service": (
                "symlink",
                "../chrony.service",
            ),
            "./usr/sbin/chronyd": b"elf",
            "./usr/bin/chronyc": b"elf",
            "./usr/share/doc/chrony/README": b"ignore me",
        },
        control_text=(
            "Package: chrony\n"
            "Version: 4.5-1ubuntu4\n"
            "Pre-Depends: init-system-helpers (>= 1.54~)\n"
            "Depends: adduser,\n"
            " libc6 (>= 2.38), ucf | debconf\n"
        ),
        postinst=(
            "#!/bin/sh\n"
            "ucf --three-way /usr/share/chrony/chrony.conf /etc/chrony/chrony.conf\n"
            "ucf --three-way /usr/share/chrony/chrony.keys /etc/chrony/chrony.keys\n"
        ),
    )

    contents = parse_deb_archive(deb)
    result = analyze_archive(
        contents,
        distro="ubuntu",
        package="chrony",
        version="4.5-1ubuntu4",
        max_preview_lines=2,
    )

    assert result.etc_dirs == ["/etc/chrony", "/etc/chrony/conf.d"]
    assert result.etc_files == [
        "/etc/chrony/binary.dat",
        "/etc/chrony/conf.d/README",
    ]
    assert result.binaries == ["/usr/bin/chronyc", "/usr/sbin/chronyd"]
    assert len(result.systemd_units) == 1
    assert result.systemd_units[0].name == "chrony.service"
    assert result.systemd_units[0].aliases == ["chronyd.service"]
    assert result.script_etc_hints == [
        "/etc/chrony/chrony.conf",
        "/etc/chrony/chrony.keys",
    ]
    assert result.install_script_preview is not None
    assert "ucf --three-way" in result.install_script_preview
    assert len(result.config_previews) == 1
    assert result.config_previews[0].path == "/etc/chrony/conf.d/README"
    assert result.config_previews[0].content == "line1\nline2"
    assert result.config_previews[0].truncated is True
    assert result.depends == [
        "init-system-helpers",
        "adduser",
        "libc6",
        "ucf",
        "debconf",
    ]
    assert result.is_metapackage is False


def test_parse_arch_archive_filters_metadata_and_reads_pkginfo() -> None:
    arch_pkg = build_arch_pkg(
        {
            "etc/chrony.conf": b"pool pool.ntp.org iburst\n",
            "usr/lib/systemd/system/chronyd.service": b"[Unit]\nDescription=Chrony\n",
            "usr/bin/chronyd": b"elf",
            "usr/bin/chronyc": ("symlink", "chronyd"),
            "usr/share/man/man8/chronyd.8.gz": b"man",
        },
        pkginfo=(
            "pkgname = chrony\npkgver = 4.9-1\ndepend = glibc\ndepend = libcap>=2.0\n"
        ),
        install_script="post_install() { echo /etc/chrony.keys; }\n",
    )

    contents = parse_arch_archive(arch_pkg, "chrony-4.9-1-x86_64.pkg.tar.xz")
    result = analyze_archive(contents, distro="arch", package="chrony", version="4.9-1")

    assert result.etc_files == ["/etc/chrony.conf"]
    assert result.binaries == ["/usr/bin/chronyc", "/usr/bin/chronyd"]
    assert [u.name for u in result.systemd_units] == ["chronyd.service"]
    assert result.depends == ["glibc", "libcap"]
    assert result.script_etc_hints == ["/etc/chrony.keys"]
    assert result.config_previews[0].content == "pool pool.ntp.org iburst"


def test_parse_rpm_archive_reads_cpio_ghost_and_postin() -> None:
    rpm = build_rpm(
        {
            "./etc/chrony.conf": b"sourcedir /run/chrony-dhcp\n",
            "./etc/chrony.d": None,
            "./etc/chrony.link": ("symlink", "/etc/chrony.conf"),
            "./usr/lib/systemd/system/chronyd.service": b"[Install]\nAlias=ntp.service\n",
            "./usr/sbin/chronyd": b"elf",
        },
        postin="echo 'touching /etc/chrony.keys'\n",
        requires=[
            "rpmlib(CompressedFileNames)",
            "/bin/sh",
            "libc.so.6()(64bit)",
            "systemd",
            "tzdata",
        ],
        ghost_files=["/etc/chrony.drift", "/var/lib/chrony/drift"],
    )

    contents = parse_rpm_archive(rpm)
    result = analyze_archive(
        contents, distro="fedora", package="chrony", version="4.6-1.fc45"
    )

    assert result.etc_files == ["/etc/chrony.conf", "/etc/chrony.link"]
    assert result.etc_dirs == ["/etc/chrony.d"]
    assert result.binaries == ["/usr/sbin/chronyd"]
    assert len(result.systemd_units) == 1
    assert result.systemd_units[0].aliases == ["ntp.service"]
    assert result.depends == ["systemd", "tzdata"]
    assert result.script_etc_hints == ["/etc/chrony.drift", "/etc/chrony.keys"]


def test_malformed_archives_raise_clear_errors() -> None:
    with pytest.raises(ValueError, match="missing ar magic"):
        parse_deb_archive(b"not an ar archive")

    deb_no_data = build_ar([("debian-binary", b"2.0\n")])
    with pytest.raises(ValueError, match="missing data.tar"):
        parse_deb_archive(deb_no_data)

    with pytest.raises(ValueError, match="missing RPM lead"):
        parse_rpm_archive(b"short")

    with pytest.raises(ValueError, match="Invalid RPM header magic"):
        parse_rpm_archive(RPM_LEAD_MAGIC + b"\x00" * 120)

    with pytest.raises(ValueError, match="Truncated RPM header"):
        parse_rpm_archive(
            RPM_LEAD_MAGIC + b"\x00" * 92 + b"\x8e\xad\xe8\x01\x00\x00\x00\x00"
        )


def test_tar_hardlinks_and_unnormalized_file_keys() -> None:
    deb = build_deb(
        {
            "./usr/bin/git": b"elf",
            "./usr/bin/git-receive-pack": ("hardlink", "./usr/bin/git"),
            "./etc/demo.conf": b"a=1\n",
            "./etc/demo-alias.conf": ("hardlink", "./etc/demo.conf"),
        }
    )
    res = analyze_archive(parse_deb_archive(deb), distro="ubuntu", package="git")
    assert res.binaries == ["/usr/bin/git", "/usr/bin/git-receive-pack"]
    assert res.etc_files == ["/etc/demo-alias.conf", "/etc/demo.conf"]
    assert [p.path for p in res.config_previews] == [
        "/etc/demo-alias.conf",
        "/etc/demo.conf",
    ]

    unnorm = analyze_archive(
        ArchiveContents(files={"etc/foo.conf": b"k=v\n"}),
        distro="custom",
        package="foo",
    )
    assert unnorm.etc_files == ["/etc/foo.conf"]
    assert len(unnorm.config_previews) == 1
    assert unnorm.config_previews[0].content == "k=v"


def test_analyzer_byte_truncation_scripts_and_legacy_paths() -> None:
    contents = ArchiveContents(
        files={
            "/etc/big.conf": b"a" * 200,
            "/lib/systemd/system/demo.service": b"[Install]\nAlias=demo-alt.service\n",
            "/bin/demo": b"elf",
            "/sbin/demod": b"elf",
        },
        install_script="#!/bin/sh\necho 'no etc paths here'\n",
    )

    no_script = analyze_archive(
        contents,
        distro="ubuntu",
        package="demo",
        include_scripts=False,
        max_preview_bytes=64,
    )
    assert no_script.binaries == ["/bin/demo", "/sbin/demod"]
    assert no_script.systemd_units[0].path == "/lib/systemd/system/demo.service"
    assert no_script.systemd_units[0].aliases == ["demo-alt.service"]
    assert no_script.config_previews[0].truncated is True
    assert len(no_script.config_previews[0].content) == 64
    assert no_script.install_script_preview is None

    with_script = analyze_archive(
        contents,
        distro="ubuntu",
        package="demo",
        include_scripts=True,
    )
    assert with_script.install_script_preview is not None
    assert "no etc paths here" in with_script.install_script_preview


def test_metapackage_and_split_package_formatting() -> None:
    meta_deb = build_deb(
        {"./usr/share/doc/nginx/copyright": b"MIT\n"},
        control_text="Package: nginx\nVersion: 1.24\nDepends: nginx-common, nginx-core\n",
    )
    res = analyze_archive(
        parse_deb_archive(meta_deb), distro="ubuntu", package="nginx", version="1.24"
    )
    assert res.is_metapackage is True
    assert res.depends == ["nginx-common", "nginx-core"]

    text = format_probe_text(ProbeReport(nix_package="nginx", results=[res]))
    assert "Metapackage hint:" in text
    assert "nginx-common, nginx-core" in text

    split_deb = build_deb(
        {"./usr/sbin/nginx": b"elf"},
        control_text="Package: nginx\nVersion: 1.24\nDepends: libc6, nginx-common\n",
    )
    split_res = analyze_archive(
        parse_deb_archive(split_deb), distro="ubuntu", package="nginx", version="1.24"
    )
    assert split_res.is_metapackage is False
    split_text = format_probe_text(
        ProbeReport(nix_package="nginx", results=[split_res])
    )
    assert (
        "No /etc files in this package; direct depends: nginx-common, libc6"
        in split_text
    )
