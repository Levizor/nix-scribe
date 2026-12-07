from __future__ import annotations

import gzip
import json
import lzma
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from nix_scribe.tools.probe import runner as probe_runner
from nix_scribe.tools.probe.cache import get_probe_cache_dir, probe_cache_path
from nix_scribe.tools.probe.models import ArchiveContents
from nix_scribe.tools.probe.providers import (
    DistroProvider,
    ProbeContext,
    ProviderRegistry,
)
from nix_scribe.tools.probe.runner import probe_package, resolve_distro_packages
from nix_scribe.tools.probe.ui import ProbeProgress
from tests.tools.probe.helpers import (
    build_arch_pkg,
    build_deb,
    build_fedora_primary_sqlite,
    build_rpm,
    build_tar,
)


def test_get_probe_cache_dir_respects_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    custom = tmp_path / "custom-cache"
    monkeypatch.setenv("NIX_SCRIBE_CACHE_DIR", str(custom))
    assert get_probe_cache_dir() == custom / "probes"

    monkeypatch.delenv("NIX_SCRIBE_CACHE_DIR")
    xdg = tmp_path / "xdg-cache"
    monkeypatch.setenv("XDG_CACHE_HOME", str(xdg))
    assert get_probe_cache_dir() == xdg / "nix-scribe" / "probes"


def test_resolve_distro_packages_pkgmap_overrides_and_aur_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(probe_runner.pkgmap, "set_default_variant", lambda _v: None)

    def fake_resolve(
        package: str,
        from_repo: str | None = None,
        to_repo: str | None = None,
        fallback: bool = False,
    ) -> Any:
        assert from_repo == "nixpkgs"
        assert fallback is True
        if package == "auto-cpufreq" and to_repo == "aur":
            return SimpleNamespace(name="auto-cpufreq")
        if package == "openssh" and to_repo == "arch":
            return SimpleNamespace(name="openssh")
        return None

    monkeypatch.setattr(probe_runner.pkgmap, "resolve", fake_resolve)

    resolved = resolve_distro_packages(
        "openssh",
        ["ubuntu", "fedora", "arch"],
        overrides={"ubuntu": "openssh-server"},
    )
    assert resolved == {
        "ubuntu": ("openssh-server", "override", "ubuntu"),
        "fedora": (None, "unresolved", "fedora"),
        "arch": ("openssh", "pkgmap", "arch"),
    }

    aur_fallback = resolve_distro_packages("auto-cpufreq", ["arch"])
    assert aur_fallback == {
        "arch": ("auto-cpufreq", "pkgmap:aur", "aur"),
    }


def test_probe_package_parallel_caching_upgrades_and_corrupt_recovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(probe_runner.pkgmap, "set_default_variant", lambda _v: None)
    monkeypatch.setattr(
        probe_runner.pkgmap,
        "resolve",
        lambda package, from_repo=None, to_repo=None, fallback=False: SimpleNamespace(
            name=package
        ),
    )

    deb_bytes = build_deb(
        {"./etc/chrony/chrony.conf": b"line1\nline2\nline3\n"},
        control_text="Package: chrony\nVersion: 4.5-1ubuntu4\n",
        postinst="#!/bin/sh\necho ok\n",
    )
    rpm_bytes = build_rpm({"./etc/chrony.conf": b"pool fedora.pool.ntp.org\n"})
    arch_bytes = build_arch_pkg({"etc/chrony.conf": b"pool arch.pool.ntp.org\n"})

    ubuntu_packages_xz = lzma.compress(
        b"Package: chrony\nVersion: 4.5-1ubuntu4\nFilename: pool/main/c/chrony/chrony.deb\n\n"
        b"Package: chrony-extra\nSource: chrony\nVersion: 4.5-1ubuntu4\n"
        b"Filename: pool/main/c/chrony/chrony-extra.deb\n"
    )
    fedora_sqlite_gz = gzip.compress(
        build_fedora_primary_sqlite(
            [
                (
                    "chrony",
                    "x86_64",
                    "4.6",
                    "1.fc45",
                    "Packages/c/chrony.rpm",
                    "chrony-4.6-1.fc45.src.rpm",
                )
            ]
        )
    )
    fedora_repomd = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<repomd xmlns="http://linux.duke.edu/metadata/repo">'
        b'<data type="primary_db"><location href="repodata/primary.sqlite.gz"/></data>'
        b"</repomd>"
    )
    arch_search_json = json.dumps(
        {
            "results": [
                {
                    "pkgname": "chrony",
                    "repo": "extra",
                    "arch": "x86_64",
                    "pkgver": "4.9",
                    "pkgrel": "1",
                    "filename": "chrony-4.9-1-x86_64.pkg.tar.xz",
                }
            ]
        }
    ).encode("utf-8")

    calls: list[str] = []

    def fake_http_get(url: str) -> bytes:
        calls.append(url)
        if url.endswith("main/binary-amd64/Packages.xz"):
            return ubuntu_packages_xz
        if url.endswith("pool/main/c/chrony/chrony.deb"):
            return deb_bytes
        if url.endswith("/releases/"):
            return b'<a href="44/">44/</a><a href="45/">45/</a>'
        if url.endswith("/repodata/repomd.xml"):
            return fedora_repomd
        if url.endswith("/repodata/primary.sqlite.gz"):
            return fedora_sqlite_gz
        if url.endswith("/Packages/c/chrony.rpm"):
            return rpm_bytes
        if "archlinux.org/packages/search/json/" in url:
            return arch_search_json
        if url.endswith("/chrony-4.9-1-x86_64.pkg.tar.xz"):
            return arch_bytes
        raise AssertionError(f"Unexpected URL: {url}")

    statuses: list[str] = []

    class RecordingProgress(ProbeProgress):
        def set_status(self, message: str) -> None:
            statuses.append(message)

    report1 = probe_package(
        "chrony",
        cache_dir=tmp_path,
        include_previews=False,
        http_get=fake_http_get,
        progress=RecordingProgress(),
    )
    assert [r.distro for r in report1.results] == ["ubuntu", "fedora", "arch"]
    assert all(r.error is None for r in report1.results)
    assert all(r.from_cache is False for r in report1.results)
    assert report1.results[0].related_packages == ["chrony-extra"]
    assert any("Probing ubuntu: chrony" in s for s in statuses)
    assert any("Decompressing Fedora 45 primary_db" in s for s in statuses)

    calls.clear()
    report2 = probe_package(
        "chrony",
        cache_dir=tmp_path,
        include_previews=False,
        http_get=fake_http_get,
    )
    assert calls == []
    assert all(r.from_cache is True for r in report2.results)
    assert report2.results[0].related_packages == ["chrony-extra"]

    # Upgrading from no-previews -> previews refreshes cache
    calls.clear()
    report3 = probe_package(
        "chrony",
        distros=["ubuntu"],
        cache_dir=tmp_path,
        include_previews=True,
        max_preview_lines=2,
        http_get=fake_http_get,
    )
    assert len(calls) > 0
    assert report3.results[0].from_cache is False
    assert report3.results[0].config_previews[0].content == "line1\nline2"

    # Requesting more preview lines invalidates smaller cached preview
    calls.clear()
    report4 = probe_package(
        "chrony",
        distros=["ubuntu"],
        cache_dir=tmp_path,
        include_previews=True,
        max_preview_lines=10,
        http_get=fake_http_get,
    )
    assert len(calls) > 0
    assert report4.results[0].config_previews[0].content == "line1\nline2\nline3"

    # Requesting fewer preview lines from a larger cache re-truncates without network
    calls.clear()
    report4_smaller = probe_package(
        "chrony",
        distros=["ubuntu"],
        cache_dir=tmp_path,
        include_previews=True,
        max_preview_lines=1,
        http_get=fake_http_get,
    )
    assert calls == []
    assert report4_smaller.results[0].from_cache is True
    assert report4_smaller.results[0].config_previews[0].content == "line1"
    assert report4_smaller.results[0].config_previews[0].truncated is True

    # Different Ubuntu release uses isolated cache scope
    calls.clear()
    jammy_report = probe_package(
        "chrony",
        distros=["ubuntu"],
        ubuntu_release="jammy",
        cache_dir=tmp_path,
        include_previews=False,
        http_get=fake_http_get,
    )
    assert len(calls) > 0
    assert jammy_report.results[0].from_cache is False
    assert probe_cache_path(tmp_path, "ubuntu", "chrony", scope="jammy").exists()
    assert probe_cache_path(tmp_path, "ubuntu", "chrony", scope="noble").exists()

    # Requesting scripts invalidates cache written without scripts
    calls.clear()
    report5 = probe_package(
        "chrony",
        distros=["ubuntu"],
        cache_dir=tmp_path,
        include_previews=True,
        include_scripts=True,
        max_preview_lines=10,
        http_get=fake_http_get,
    )
    assert len(calls) > 0
    assert report5.results[0].install_script_preview is not None
    assert "echo ok" in report5.results[0].install_script_preview

    # Corrupt cache file is safely ignored and rebuilt
    ubuntu_cache = probe_cache_path(tmp_path, "ubuntu", "chrony", scope="noble")
    ubuntu_cache.write_text("{corrupt json", encoding="utf-8")
    calls.clear()
    report6 = probe_package(
        "chrony",
        distros=["ubuntu"],
        cache_dir=tmp_path,
        include_previews=False,
        http_get=fake_http_get,
    )
    assert len(calls) > 0
    assert report6.results[0].from_cache is False

    # Expired TTL triggers refresh
    import os

    os.utime(ubuntu_cache, (1, 1))
    calls.clear()
    report6_expired = probe_package(
        "chrony",
        distros=["ubuntu"],
        cache_dir=tmp_path,
        include_previews=False,
        http_get=fake_http_get,
    )
    assert len(calls) > 0
    assert report6_expired.results[0].from_cache is False

    # --refresh bypasses valid cache
    calls.clear()
    report7 = probe_package(
        "chrony",
        distros=["ubuntu"],
        cache_dir=tmp_path,
        include_previews=False,
        force_refresh=True,
        http_get=fake_http_get,
    )
    assert len(calls) > 0
    assert report7.results[0].from_cache is False


def test_arch_provider_falls_back_to_aur_on_missing_official_pkg(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(probe_runner.pkgmap, "set_default_variant", lambda _v: None)

    aur_tar = gzip.compress(
        build_tar(
            {
                "my-aur-tool/PKGBUILD": (
                    b'package() { install -Dm755 tool "$pkgdir/usr/bin/my-aur-tool"; }\n'
                )
            }
        )
    )

    def fake_http_get(url: str) -> bytes:
        if "archlinux.org/packages/search/json/" in url:
            return b'{"results": []}'
        if "aur.archlinux.org/rpc/v5/info/my-aur-tool" in url:
            return json.dumps(
                {
                    "results": [
                        {
                            "Name": "my-aur-tool",
                            "Version": "1.0-1",
                            "URLPath": "/cgit/aur.git/snapshot/my-aur-tool.tar.gz",
                        }
                    ]
                }
            ).encode("utf-8")
        if url.endswith("/cgit/aur.git/snapshot/my-aur-tool.tar.gz"):
            return aur_tar
        raise AssertionError(f"Unexpected URL: {url}")

    report = probe_package(
        "my-aur-tool",
        distros=["arch"],
        overrides={"arch": "my-aur-tool"},
        cache_dir=tmp_path,
        http_get=fake_http_get,
    )
    assert len(report.results) == 1
    res = report.results[0]
    assert res.distro == "aur"
    assert res.resolution_source == "override:aur"
    assert res.binaries == ["/usr/bin/my-aur-tool"]


def test_deduplication_unresolved_distro_and_custom_provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(probe_runner.pkgmap, "set_default_variant", lambda _v: None)
    monkeypatch.setattr(probe_runner.pkgmap, "resolve", lambda *a, **kw: None)

    class DummyAlpineProvider(DistroProvider):
        name = "alpine"
        pkgmap_repo = "alpine"
        default_enabled = True

        def fetch_and_parse(
            self, package: str, ctx: ProbeContext
        ) -> tuple[str | None, ArchiveContents]:
            return "1.2.3-r0", ArchiveContents(
                files={"/etc/dummy.conf": b"enabled=true\n"}
            )

    registry = ProviderRegistry()
    registry.register(DummyAlpineProvider())

    unresolved = probe_package("missing", cache_dir=tmp_path, registry=registry)
    assert len(unresolved.results) == 1
    assert unresolved.results[0].package is None
    assert unresolved.results[0].error is not None
    assert "pass --override alpine=<pkg>" in unresolved.results[0].error

    deduped = probe_package(
        "dummy",
        distros=["alpine", "alpine"],
        overrides={"alpine": "dummy"},
        cache_dir=tmp_path,
        registry=registry,
    )
    assert [r.distro for r in deduped.results] == ["alpine"]
    assert deduped.results[0].etc_files == ["/etc/dummy.conf"]


def test_failed_probe_is_not_cached(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(probe_runner.pkgmap, "set_default_variant", lambda _v: None)
    monkeypatch.setattr(
        probe_runner.pkgmap,
        "resolve",
        lambda package, from_repo=None, to_repo=None, fallback=False: SimpleNamespace(
            name=package
        ),
    )

    def failing_http(_url: str) -> bytes:
        raise RuntimeError("network down")

    report = probe_package(
        "chrony", distros=["arch"], cache_dir=tmp_path, http_get=failing_http
    )
    assert report.results[0].error == "network down"
    assert not (tmp_path / "arch" / "chrony.json").exists()
