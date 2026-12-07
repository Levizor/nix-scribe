from __future__ import annotations

import gzip
import json
import lzma
from pathlib import Path

import pytest

from nix_scribe.tools.probe.analyzer import analyze_archive
from nix_scribe.tools.probe.cli import format_probe_text
from nix_scribe.tools.probe.models import ArchiveContents, ProbeReport
from nix_scribe.tools.probe.providers import (
    ArchProvider,
    AurProvider,
    DistroProvider,
    FedoraProvider,
    ProbeContext,
    ProviderRegistry,
    UbuntuProvider,
)
from nix_scribe.tools.probe.providers.aur import parse_aur_snapshot
from nix_scribe.tools.probe.providers.fedora import (
    discover_latest_fedora_release,
    parse_fedora_repomd_primary_db,
)
from nix_scribe.tools.probe.providers.ubuntu import parse_debian_packages_index
from tests.tools.probe.helpers import (
    build_deb,
    build_fedora_primary_sqlite,
    build_rpm,
    build_tar,
)


def test_parse_debian_packages_index_and_source_field() -> None:
    raw = """\
Package: chrony
Version: 4.5-1ubuntu4
Filename: pool/main/c/chrony/chrony_4.5-1ubuntu4_amd64.deb

Package: openssh-server
Source: openssh (1:9.6p1-3ubuntu13)
Version: 1:9.6p1-3ubuntu13
Filename: pool/main/o/openssh/openssh-server.deb
"""
    parsed = parse_debian_packages_index(raw)
    assert parsed["chrony"] == {
        "filename": "pool/main/c/chrony/chrony_4.5-1ubuntu4_amd64.deb",
        "version": "4.5-1ubuntu4",
    }
    assert parsed["openssh-server"]["source"] == "openssh"


def test_ubuntu_provider_universe_fallback_siblings_and_source_error(
    tmp_path: Path,
) -> None:
    ubuntu_main_xz = lzma.compress(
        b"Package: openssh-client\n"
        b"Source: openssh\n"
        b"Version: 1:9.6p1\n"
        b"Filename: pool/main/o/openssh/openssh-client.deb\n\n"
        b"Package: openssh-server\n"
        b"Source: openssh (1:9.6p1)\n"
        b"Version: 1:9.6p1\n"
        b"Filename: pool/main/o/openssh/openssh-server.deb\n"
    )
    ubuntu_universe_xz = lzma.compress(
        b"Package: btop\nVersion: 1.3.0-1\nFilename: pool/universe/b/btop/btop.deb\n\n"
        b"Package: openssh-tests\nSource: openssh\nVersion: 1:9.6p1\n"
        b"Filename: pool/universe/o/openssh/openssh-tests.deb\n"
    )
    server_deb = build_deb({"./etc/ssh/sshd_config": b"Port 22\n"})
    btop_deb = build_deb({"./usr/bin/btop": b"elf"})
    tests_deb = build_deb({"./usr/bin/ssh-test": b"elf"})

    def fake_http(url: str) -> bytes:
        if url.endswith("main/binary-amd64/Packages.xz"):
            return ubuntu_main_xz
        if url.endswith("universe/binary-amd64/Packages.xz"):
            return ubuntu_universe_xz
        if url.endswith("openssh-server.deb"):
            return server_deb
        if url.endswith("btop.deb"):
            return btop_deb
        if url.endswith("openssh-tests.deb"):
            return tests_deb
        raise AssertionError(f"Unexpected URL: {url}")

    provider = UbuntuProvider()
    ctx = ProbeContext(cache_dir=tmp_path, http_get=fake_http)

    ver, btop_contents = provider.fetch_and_parse("btop", ctx)
    assert ver == "1.3.0-1"
    assert "/usr/bin/btop" in btop_contents.files

    _, ssh_contents = provider.fetch_and_parse("openssh-server", ctx)
    assert ssh_contents.related_packages == ["openssh-client"]

    _, tests_contents = provider.fetch_and_parse("openssh-tests", ctx)
    assert tests_contents.related_packages == ["openssh-client", "openssh-server"]

    with pytest.raises(LookupError, match="Ubuntu source package") as exc_info:
        provider.fetch_and_parse("openssh", ctx)
    assert "openssh-client, openssh-server, openssh-tests" in str(exc_info.value)


def test_fedora_provider_siblings_source_rpm_error_and_repomd_validation(
    tmp_path: Path,
) -> None:
    with pytest.raises(RuntimeError, match="primary_db"):
        parse_fedora_repomd_primary_db(
            b'<repomd xmlns="http://linux.duke.edu/metadata/repo"></repomd>'
        )

    bad_rel_ctx = ProbeContext(cache_dir=tmp_path, http_get=lambda _u: b"<html></html>")
    with pytest.raises(RuntimeError, match="latest Fedora release"):
        discover_latest_fedora_release(bad_rel_ctx)

    sqlite_gz = gzip.compress(
        build_fedora_primary_sqlite(
            [
                (
                    "openssh",
                    "x86_64",
                    "10.5p1",
                    "1.fc45",
                    "Packages/o/openssh.rpm",
                    "openssh-10.5p1-1.fc45.src.rpm",
                ),
                (
                    "openssh-server",
                    "x86_64",
                    "10.5p1",
                    "1.fc45",
                    "Packages/o/openssh-server.rpm",
                    "openssh-10.5p1-1.fc45.src.rpm",
                ),
                (
                    "openssh-clients",
                    "x86_64",
                    "10.5p1",
                    "1.fc45",
                    "Packages/o/openssh-clients.rpm",
                    "openssh-10.5p1-1.fc45.src.rpm",
                ),
                (
                    "openssh-debuginfo",
                    "x86_64",
                    "10.5p1",
                    "1.fc45",
                    "Packages/o/openssh-debuginfo.rpm",
                    "openssh-10.5p1-1.fc45.src.rpm",
                ),
                (
                    "foo-daemon",
                    "x86_64",
                    "1.0",
                    "1.fc45",
                    "Packages/f/foo-daemon.rpm",
                    "foo-1.0-1.fc45.src.rpm",
                ),
            ]
        )
    )
    repomd = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<repomd xmlns="http://linux.duke.edu/metadata/repo">'
        b'<data type="primary_db"><location href="repodata/primary.sqlite.gz"/></data>'
        b"</repomd>"
    )
    openssh_rpm = build_rpm({"./etc/ssh/moduli": b"moduli\n"})

    def fake_http(url: str) -> bytes:
        if url.endswith("/releases/"):
            return b'<a href="44/">44/</a><a href="45/">45/</a>'
        if url.endswith("/repodata/repomd.xml"):
            return repomd
        if url.endswith("/repodata/primary.sqlite.gz"):
            return sqlite_gz
        if url.endswith("/Packages/o/openssh.rpm"):
            return openssh_rpm
        raise AssertionError(f"Unexpected URL: {url}")

    provider = FedoraProvider()
    ctx = ProbeContext(cache_dir=tmp_path, http_get=fake_http)

    ver, contents = provider.fetch_and_parse("openssh", ctx)
    assert ver == "10.5p1-1.fc45"
    assert contents.related_packages == ["openssh-clients", "openssh-server"]

    with pytest.raises(LookupError, match="Fedora source RPM") as exc_info:
        provider.fetch_and_parse("foo", ctx)
    assert "foo-daemon" in str(exc_info.value)


def test_parse_aur_snapshot_var_expansion_comments_and_unresolved_vars() -> None:
    aur_tar = gzip.compress(
        build_tar(
            {
                "auto-cpufreq/.SRCINFO": (
                    b"pkgbase = auto-cpufreq\n"
                    b"\tpkgver = 3.2.0\n"
                    b"\tinstall = auto-cpufreq.install\n"
                    b"\tdepends = python\n"
                    b"\tdepends = dmidecode>=3.0\n"
                    b"\tbackup = etc/auto-cpufreq.conf\n"
                ),
                "auto-cpufreq/PKGBUILD": (
                    b"pkgname=auto-cpufreq\n"
                    b"_cli=auto-cpufreq-cli\n"
                    b"package() {\n"
                    b'  # install -Dm755 old "$pkgdir/usr/bin/should-ignore"\n'
                    b'  install -Dm755 loop "$pkgdir/usr/bin/$unknown_loop_var"\n'
                    b'  install -Dm644 auto-cpufreq.service "$pkgdir/usr/lib/systemd/system/$pkgname.service"\n'
                    b'  install -Dm755 bin/auto-cpufreq "$pkgdir/usr/bin/$pkgname"\n'
                    b'  install -Dm755 bin/cli "$pkgdir/usr/bin/${_cli}"\n'
                    b'  install -Dm644 auto-cpufreq.conf "$pkgdir/etc/$pkgname.conf"\n'
                    b"}\n"
                ),
                "auto-cpufreq/auto-cpufreq.service": (
                    b"[Unit]\nDescription=auto-cpufreq\n[Install]\nAlias=cpufreq.service\n"
                ),
                "auto-cpufreq/auto-cpufreq.conf": b"[charger]\ngovernor = performance\n",
                "auto-cpufreq/auto-cpufreq.install": (
                    b"post_install() { echo /etc/auto-cpufreq.override.conf; }\n"
                ),
            }
        )
    )

    contents = parse_aur_snapshot(aur_tar)
    result = analyze_archive(
        contents, distro="aur", package="auto-cpufreq", version="3.2.0-1"
    )

    assert result.source_type == "recipe"
    assert result.etc_files == ["/etc/auto-cpufreq.conf"]
    assert result.binaries == ["/usr/bin/auto-cpufreq", "/usr/bin/auto-cpufreq-cli"]
    assert len(result.systemd_units) == 1
    assert result.systemd_units[0].name == "auto-cpufreq.service"
    assert result.systemd_units[0].aliases == ["cpufreq.service"]
    assert result.depends == ["python", "dmidecode"]
    assert result.script_etc_hints == ["/etc/auto-cpufreq.override.conf"]
    assert result.config_previews[0].content == "[charger]\ngovernor = performance"
    assert result.recipe_preview is not None
    assert "package()" in result.recipe_preview
    rendered = format_probe_text(
        ProbeReport(nix_package="auto-cpufreq", results=[result])
    )
    assert "[recipe]" in rendered
    assert "PKGBUILD:" in rendered

    root_dotfile_tar = gzip.compress(
        build_tar(
            {
                "./.SRCINFO": b"pkgbase = flat\n\tbackup = etc/flat.conf\n",
                "./PKGBUILD": b"pkgname=flat\n",
            }
        )
    )
    flat_contents = parse_aur_snapshot(root_dotfile_tar)
    assert "/etc/flat.conf" in flat_contents.declared_paths


def test_aur_provider_rpc_depends_fallback_and_not_found(tmp_path: Path) -> None:
    aur_tar = gzip.compress(
        build_tar(
            {
                "tiny/PKGBUILD": (
                    b"pkgname=tiny\n"
                    b'package() { install -Dm755 tiny "$pkgdir/usr/bin/$pkgname"; }\n'
                )
            }
        )
    )

    def fake_http(url: str) -> bytes:
        if url.endswith("/info/missing"):
            return b'{"results": []}'
        if url.endswith("/info/tiny"):
            return json.dumps(
                {
                    "results": [
                        {
                            "Name": "tiny",
                            "Version": "0.1-1",
                            "URLPath": "/cgit/aur.git/snapshot/tiny.tar.gz",
                            "Depends": ["glibc", "openssl>=3.0"],
                        }
                    ]
                }
            ).encode("utf-8")
        if url.endswith("/tiny.tar.gz"):
            return aur_tar
        raise AssertionError(f"Unexpected URL: {url}")

    provider = AurProvider()
    ctx = ProbeContext(cache_dir=tmp_path, http_get=fake_http)

    ver, contents = provider.fetch_and_parse("tiny", ctx)
    assert ver == "0.1-1"
    assert contents.depends == ["glibc", "openssl"]
    assert "/usr/bin/tiny" in contents.declared_paths

    with pytest.raises(LookupError, match="not found in AUR"):
        provider.fetch_and_parse("missing", ctx)


def test_arch_provider_not_found_and_custom_registry(tmp_path: Path) -> None:
    arch = ArchProvider()
    ctx = ProbeContext(cache_dir=tmp_path, http_get=lambda _u: b'{"results": []}')
    with pytest.raises(LookupError, match="official Arch repositories"):
        arch.fetch_and_parse("nonexistent", ctx)

    class DummyAlpineProvider(DistroProvider):
        name = "alpine"
        pkgmap_repo = "alpine"
        default_enabled = True

        def fetch_and_parse(
            self, package: str, ctx: ProbeContext
        ) -> tuple[str | None, ArchiveContents]:
            return "1.0-r0", ArchiveContents(files={"/etc/dummy.conf": b"ok=1\n"})

    registry = ProviderRegistry()
    registry.register(DummyAlpineProvider())
    assert registry.names() == ("alpine",)
    assert registry.default_names() == ["alpine"]
    with pytest.raises(ValueError, match="Unsupported distro 'gentoo'"):
        registry.get("gentoo")
