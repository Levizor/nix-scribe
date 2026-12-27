from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from pkgmap.schema import PackageCategory, PackageResolution

from nix_scribe.lib.packages.models import DiscoveredPackage, InstallReason
from nix_scribe.lib.packages.pkgmap_resolver import PkgmapPackageResolver


def test_resolve_single_package(monkeypatch: pytest.MonkeyPatch) -> None:
    def mock_resolve(
        package: str,
        from_repo: str | None = None,
        to_repo: str | None = None,
        db_path: Path | str | None = None,
        fallback: bool = False,
    ) -> PackageResolution | None:
        assert from_repo == "debian"
        assert to_repo == "nixpkgs"
        if package == "batcat":
            return PackageResolution(
                name="bat", version="0.24.0", repo="nix_unstable", repo_family="nix"
            )
        return None

    monkeypatch.setattr("pkgmap.resolve", mock_resolve)

    resolver = PkgmapPackageResolver()
    pkg = DiscoveredPackage(
        name="batcat", repository="debian", reason=InstallReason.EXPLICIT
    )

    resolved = resolver.resolve(pkg)

    assert resolved is not None
    assert resolved.name == "bat"
    assert resolved.original == pkg
    assert resolved.repository == "debian"
    assert resolved.is_explicit


def test_resolve_package_not_found(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("pkgmap.resolve", lambda **kwargs: None)

    resolver = PkgmapPackageResolver()
    pkg = DiscoveredPackage(name="nonexistent-app", repository="debian")

    resolved = resolver.resolve(pkg)

    assert resolved is None


def test_resolve_many_mixed_repositories(monkeypatch: pytest.MonkeyPatch) -> None:
    batch_calls: list[tuple[tuple[str, ...], str | None, str | None, Any]] = []

    def mock_resolve_batch(
        packages: list[str],
        from_repo: str | None = None,
        to_repo: str | None = None,
        db_path: Path | str | None = None,
        fallback: bool = False,
    ) -> dict[str, PackageResolution | None]:
        batch_calls.append((tuple(packages), from_repo, to_repo, db_path))
        if from_repo == "debian":
            return {
                "batcat": PackageResolution(
                    name="bat",
                    version="0.24.0",
                    repo="nix_unstable",
                    repo_family="nix",
                ),
                "unknown-pkg": None,
                "fd-find": PackageResolution(
                    name="fd",
                    version="10.1.0",
                    repo="nix_unstable",
                    repo_family="nix",
                ),
            }
        elif from_repo == "arch":
            return {
                "ripgrep": PackageResolution(
                    name="ripgrep",
                    version="14.1.0",
                    repo="nix_unstable",
                    repo_family="nix",
                ),
                "missing-arch": None,
            }
        return {}

    monkeypatch.setattr("pkgmap.resolve_batch", mock_resolve_batch)

    resolver = PkgmapPackageResolver()
    packages = [
        DiscoveredPackage(name="batcat", repository="debian"),
        DiscoveredPackage(name="unknown-pkg", repository="debian"),
        DiscoveredPackage(name="ripgrep", repository="arch"),
        DiscoveredPackage(name="fd-find", repository="debian"),
        DiscoveredPackage(name="missing-arch", repository="arch"),
    ]

    resolved, unmapped = resolver.resolve_many(packages)

    assert len(batch_calls) == 3
    assert batch_calls[0] == (
        ("batcat", "unknown-pkg", "fd-find"),
        "debian",
        "nixpkgs",
        None,
    )
    assert batch_calls[1] == (
        ("ripgrep", "missing-arch"),
        "arch",
        "nixpkgs",
        None,
    )
    assert batch_calls[2] == (
        ("unknown-pkg", "missing-arch"),
        None,
        "nixpkgs",
        None,
    )

    assert [p.name for p in resolved] == ["bat", "ripgrep", "fd"]
    assert [p.original.name for p in resolved] == ["batcat", "ripgrep", "fd-find"]
    assert [p.name for p in unmapped] == ["unknown-pkg", "missing-arch"]


def test_resolve_many_empty() -> None:
    resolver = PkgmapPackageResolver()
    resolved, unmapped = resolver.resolve_many([])

    assert resolved == []
    assert unmapped == []


def test_resolver_custom_and_default_db_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    custom_path = tmp_path / "custom.db"
    captured_paths: list[Path | None] = []

    def mock_resolve(
        package: str,
        from_repo: str | None = None,
        to_repo: str | None = None,
        db_path: Path | str | None = None,
        fallback: bool = False,
    ) -> PackageResolution | None:
        captured_paths.append(Path(db_path) if db_path else None)
        return PackageResolution(
            name="pkg", version="1.0", repo="nix_unstable", repo_family="nix"
        )

    monkeypatch.setattr("pkgmap.resolve", mock_resolve)

    resolver_custom = PkgmapPackageResolver(db_path=custom_path)
    assert resolver_custom.db_path == custom_path
    resolver_custom.resolve(DiscoveredPackage(name="test", repository="debian"))
    assert captured_paths[-1] == custom_path

    resolver_default = PkgmapPackageResolver()
    assert resolver_default.db_path is None
    resolver_default.resolve(DiscoveredPackage(name="test", repository="debian"))
    assert captured_paths[-1] is None


def test_resolver_variant_defaults_to_core() -> None:
    import pkgmap

    resolver = PkgmapPackageResolver()
    assert resolver.variant == "core"
    assert pkgmap.get_default_variant() == "core"


def test_resolver_variant_custom() -> None:
    import pkgmap

    resolver = PkgmapPackageResolver(variant="full")
    assert resolver.variant == "full"
    assert pkgmap.get_default_variant() == "full"
    pkgmap.set_default_variant("core")


def test_resolver_passes_fallback_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    captured_calls: list[tuple[str, str | None, str | None, bool]] = []

    def mock_resolve(
        package: str,
        from_repo: str | None = None,
        to_repo: str | None = None,
        db_path: Path | str | None = None,
        fallback: bool = False,
    ) -> PackageResolution | None:
        captured_calls.append((package, from_repo, to_repo, fallback))
        if package == "curl":
            return PackageResolution(
                name="curl", version="8.22.0", repo="nix_unstable", repo_family="nix"
            )
        return None

    monkeypatch.setattr("pkgmap.resolve", mock_resolve)

    resolver = PkgmapPackageResolver()
    pkg = DiscoveredPackage(
        name="curl", repository="fedora_41", reason=InstallReason.EXPLICIT
    )

    resolved = resolver.resolve(pkg)

    assert resolved is not None
    assert captured_calls == [("curl", "fedora_41", "nixpkgs", True)]
    assert resolved.name == "curl"
    assert resolved.original == pkg
    assert resolved.repository == "fedora_41"


def test_resolver_resolve_many_passes_fallback_flag(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    batch_calls: list[tuple[tuple[str, ...], str | None, str | None, bool]] = []

    def mock_resolve_batch(
        packages: list[str],
        from_repo: str | None = None,
        to_repo: str | None = None,
        db_path: Path | str | None = None,
        fallback: bool = False,
    ) -> dict[str, PackageResolution | None]:
        batch_calls.append((tuple(packages), from_repo, to_repo, fallback))
        if from_repo == "fedora_41":
            return {
                "curl": PackageResolution(
                    name="curl",
                    version="8.22.0",
                    repo="nix_unstable",
                    repo_family="nix",
                )
            }
        elif from_repo == "ubuntu_24_04":
            return {
                "ripgrep": PackageResolution(
                    name="ripgrep",
                    version="14.1.0",
                    repo="nix_unstable",
                    repo_family="nix",
                )
            }
        return {}

    monkeypatch.setattr("pkgmap.resolve_batch", mock_resolve_batch)

    resolver = PkgmapPackageResolver()
    packages = [
        DiscoveredPackage(name="curl", repository="fedora_41"),
        DiscoveredPackage(name="ripgrep", repository="ubuntu_24_04"),
    ]

    resolved, unmapped = resolver.resolve_many(packages)

    assert len(batch_calls) == 2
    assert (("curl",), "fedora_41", "nixpkgs", True) in batch_calls
    assert (("ripgrep",), "ubuntu_24_04", "nixpkgs", True) in batch_calls

    assert len(resolved) == 2
    assert resolved[0].name == "curl"
    assert resolved[0].repository == "fedora_41"
    assert resolved[1].name == "ripgrep"
    assert resolved[1].repository == "ubuntu_24_04"
    assert unmapped == []


def test_resolver_custom_fallback_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    captured_calls: list[tuple[str, str | None, bool]] = []

    def mock_resolve(
        package: str,
        from_repo: str | None = None,
        to_repo: str | None = None,
        db_path: Path | str | None = None,
        fallback: bool = False,
    ) -> PackageResolution | None:
        captured_calls.append((package, from_repo, fallback))
        return PackageResolution(
            name="curl", version="8.22.0", repo="nix_unstable", repo_family="nix"
        )

    monkeypatch.setattr("pkgmap.resolve", mock_resolve)

    resolver = PkgmapPackageResolver(fallback=False)
    pkg = DiscoveredPackage(name="curl", repository="fedora_41")
    resolved = resolver.resolve(pkg)

    assert resolved is not None
    assert captured_calls == [("curl", "fedora_41", False)]


def test_resolver_real_db_fedora_versioned_fallback() -> None:
    resolver = PkgmapPackageResolver(variant="core")
    pkg = DiscoveredPackage(
        name="curl", repository="fedora_41", reason=InstallReason.EXPLICIT
    )

    resolved = resolver.resolve(pkg)
    assert resolved is not None
    assert resolved.name == "curl"
    assert resolved.repository == "fedora_41"

    resolved_list, unmapped = resolver.resolve_many([pkg])
    assert len(resolved_list) == 1
    assert resolved_list[0].name == "curl"
    assert resolved_list[0].repository == "fedora_41"
    assert unmapped == []


def test_resolve_propagates_category(monkeypatch: pytest.MonkeyPatch) -> None:
    def mock_resolve(
        package: str,
        from_repo: str | None = None,
        to_repo: str | None = None,
        db_path: Path | str | None = None,
        fallback: bool = False,
    ) -> PackageResolution | None:
        if package == "fonts-roboto":
            return PackageResolution(
                name="roboto",
                version="3.016",
                repo="nix_unstable",
                repo_family="nix",
                category=PackageCategory.FONT,
            )
        return PackageResolution(
            name="bat",
            version="0.24.0",
            repo="nix_unstable",
            repo_family="nix",
            category=None,
        )

    def mock_resolve_batch(
        packages: list[str],
        from_repo: str | None = None,
        to_repo: str | None = None,
        db_path: Path | str | None = None,
        fallback: bool = False,
    ) -> dict[str, PackageResolution | None]:
        return {pkg: mock_resolve(pkg, from_repo, to_repo) for pkg in packages}

    monkeypatch.setattr("pkgmap.resolve", mock_resolve)
    monkeypatch.setattr("pkgmap.resolve_batch", mock_resolve_batch)

    resolver = PkgmapPackageResolver()
    font_pkg = DiscoveredPackage(name="fonts-roboto", repository="ubuntu")
    bat_pkg = DiscoveredPackage(name="bat", repository="ubuntu")

    single = resolver.resolve(font_pkg)
    assert single is not None
    assert single.category == "font"

    batch, unmapped = resolver.resolve_many([font_pkg, bat_pkg])
    assert unmapped == []
    by_name = {p.name: p for p in batch}
    assert by_name["roboto"].category == "font"
    assert by_name["bat"].category is None


def test_resolver_real_db_normalizes_qtile_to_python3_packages() -> None:
    resolver = PkgmapPackageResolver(variant="core")
    pkg = DiscoveredPackage(
        name="qtile", repository="arch", reason=InstallReason.EXPLICIT
    )

    resolved = resolver.resolve(pkg)
    assert resolved is not None
    assert resolved.name == "python3Packages.qtile"
    assert resolved.repository == "arch"

    resolved_list, unmapped = resolver.resolve_many([pkg])
    assert len(resolved_list) == 1
    assert resolved_list[0].name == "python3Packages.qtile"
    assert unmapped == []


def test_resolver_real_db_third_party_repo_and_explicit_fallback() -> None:
    resolver = PkgmapPackageResolver(variant="core")
    librewolf = DiscoveredPackage(
        name="librewolf", repository="librewolf", reason=InstallReason.EXPLICIT
    )
    ghostty = DiscoveredPackage(
        name="ghostty",
        repository="copr:copr.fedorainfracloud.org:scottames:ghostty",
        reason=InstallReason.EXPLICIT,
    )
    dep_pkg = DiscoveredPackage(
        name="nspr", repository="fedora_45", reason=InstallReason.DEPENDENCY
    )

    resolved, unmapped = resolver.resolve_many([librewolf, ghostty, dep_pkg])
    by_name = {p.name: p for p in resolved}
    assert "librewolf" in by_name
    assert by_name["librewolf"].exact_match is False
    assert by_name["librewolf"].repository == "librewolf"
    assert "ghostty" in by_name
    assert by_name["ghostty"].exact_match is False
    assert (
        by_name["ghostty"].repository
        == "copr:copr.fedorainfracloud.org:scottames:ghostty"
    )
    # Non-explicit packages in known repos must not fall back to project-name matching.
    assert [p.name for p in unmapped] == ["nspr"]


def test_resolver_maps_rpmfusion_repo_id_to_pkgmap_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen_repos: list[str | None] = []

    def mock_resolve_batch(
        packages: list[str],
        from_repo: str | None = None,
        to_repo: str | None = None,
        db_path: Path | str | None = None,
        fallback: bool = False,
    ) -> dict[str, PackageResolution | None]:
        seen_repos.append(from_repo)
        if from_repo == "rpmfusion_fedora_45":
            return {
                "ffmpeg": PackageResolution(
                    name="ffmpeg",
                    version="7.0",
                    repo="nix_unstable",
                    repo_family="nix",
                )
            }
        return {pkg: None for pkg in packages}

    resolver = PkgmapPackageResolver()
    resolver._known_repo_matchers = (
        frozenset({"fedora_45", "rpmfusion_fedora_45"}),
        frozenset({"fedora", "rpmfusion"}),
    )
    monkeypatch.setattr("pkgmap.resolve_batch", mock_resolve_batch)

    resolved, unmapped = resolver.resolve_many(
        [
            DiscoveredPackage(name="curl", repository="fedora_45"),
            DiscoveredPackage(name="ffmpeg", repository="rpmfusion-free-updates"),
        ]
    )

    assert "rpmfusion_fedora_45" in seen_repos
    assert [p.name for p in unmapped] == ["curl"]
    by_name = {p.name: p for p in resolved}
    assert by_name["ffmpeg"].repository == "rpmfusion-free-updates"
    assert by_name["ffmpeg"].exact_match is True
