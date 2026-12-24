from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.export.expr import (
    AnnotatedExpr,
    InlineComment,
    RawExpr,
    WithExpr,
    nix_raw,
    nix_with_expr,
)
from nix_scribe.lib.claims import PackageClaim
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.lib.packages.models import (
    DiscoveredPackage,
    InstallReason,
    PackageState,
    ResolvedPackage,
)
from nix_scribe.modules.nixos.fonts.packages import Fonts
from nix_scribe.nixscribe import NixScribe
from nix_scribe.scanners.environment.system_packages import system_packages
from nix_scribe.scanners.fonts.packages import fonts_packages
from nix_scribe.tools.eval import NixEvalResult


def _make_context(tmp_path: Path, packages: list[ResolvedPackage]) -> SystemContext:
    ctx = SystemContext(tmp_path)
    ctx._packages = PackageState(packages=packages)
    return ctx


def test_fonts_packages_is_discovered_by_loader() -> None:
    assert "fonts.packages" in ScannerLoader().discover()


def test_fonts_packages_returns_none_without_relevant_fonts(tmp_path: Path) -> None:
    assert fonts_packages.scan(_make_context(tmp_path, [])) is None

    pkgs = [
        ResolvedPackage(
            name="bat",
            original=DiscoveredPackage("bat", "arch", InstallReason.EXPLICIT),
            category=None,
        ),
        ResolvedPackage(
            name="liberation_ttf",
            original=DiscoveredPackage(
                "ttf-liberation", "arch", InstallReason.DEPENDENCY
            ),
            category="font",
        ),
    ]
    assert fonts_packages.scan(_make_context(tmp_path, pkgs)) is None


def test_fonts_packages_comments_out_preinstalled_fonts(tmp_path: Path) -> None:
    pkgs = [
        ResolvedPackage(
            name="roboto",
            original=DiscoveredPackage(
                "fonts-roboto", "ubuntu", InstallReason.EXPLICIT
            ),
            category="font",
        ),
        ResolvedPackage(
            name="dejavu_fonts",
            original=DiscoveredPackage(
                "ttf-dejavu", "arch", InstallReason.PREINSTALLED
            ),
            category="font",
        ),
    ]
    mod = fonts_packages.scan(_make_context(tmp_path, pkgs))
    assert mod is not None
    assert mod.resolve_typed_claims() == {
        PackageClaim("roboto"),
        PackageClaim("dejavu_fonts"),
    }
    assert mod.packages == WithExpr(
        scope="pkgs",
        body=[
            InlineComment("User-installed fonts"),
            AnnotatedExpr(
                value=RawExpr("roboto"), comment="from ubuntu:fonts-roboto", inline=True
            ),
            InlineComment(
                "\nPre-installed distribution fonts (commented out by default)"
            ),
            InlineComment("dejavu_fonts # from arch:ttf-dejavu"),
        ],
    )


def test_fonts_packages_routes_and_claims_explicit_fonts(tmp_path: Path) -> None:
    pkgs = [
        ResolvedPackage(
            name="roboto",
            original=DiscoveredPackage(
                "fonts-roboto", "ubuntu", InstallReason.EXPLICIT
            ),
            category="font",
        ),
        ResolvedPackage(
            name="inter",
            original=DiscoveredPackage("inter-font", "arch", InstallReason.EXPLICIT),
            category="font",
        ),
        ResolvedPackage(
            name="bat",
            original=DiscoveredPackage("bat", "arch", InstallReason.EXPLICIT),
            category=None,
        ),
    ]
    mod = fonts_packages.scan(_make_context(tmp_path, pkgs))
    assert mod is not None
    assert mod.resolve_typed_claims() == {PackageClaim("inter"), PackageClaim("roboto")}
    assert mod.packages == WithExpr(
        scope="pkgs",
        body=[
            AnnotatedExpr(
                value=RawExpr("inter"), comment="from arch:inter-font", inline=True
            ),
            AnnotatedExpr(
                value=RawExpr("roboto"), comment="from ubuntu:fonts-roboto", inline=True
            ),
        ],
    )


def test_fonts_packages_removes_fonts_from_system_packages(tmp_path: Path) -> None:
    pkgs = [
        ResolvedPackage(
            name="roboto",
            original=DiscoveredPackage(
                "fonts-roboto", "ubuntu", InstallReason.EXPLICIT
            ),
            category="font",
        ),
        ResolvedPackage(
            name="dejavu_fonts",
            original=DiscoveredPackage(
                "ttf-dejavu", "arch", InstallReason.PREINSTALLED
            ),
            category="font",
        ),
        ResolvedPackage(
            name="ripgrep",
            original=DiscoveredPackage("ripgrep", "ubuntu", InstallReason.EXPLICIT),
            category=None,
        ),
    ]
    scribe = NixScribe(
        scanners={
            "fonts.packages": fonts_packages,
            "environment.system_packages": system_packages,
        },
        root_path=tmp_path,
    )
    scribe.context._packages = PackageState(packages=pkgs)
    cfg = scribe.scan()

    font_entry = cfg.get(("fonts", "packages"))
    assert font_entry is not None
    assert isinstance(font_entry.value, WithExpr)
    assert font_entry.value.body == [
        InlineComment("User-installed fonts"),
        AnnotatedExpr(
            value=RawExpr("roboto"), comment="from ubuntu:fonts-roboto", inline=True
        ),
        InlineComment("\nPre-installed distribution fonts (commented out by default)"),
        InlineComment("dejavu_fonts # from arch:ttf-dejavu"),
    ]

    sys_entry = cfg.get(("environment", "systemPackages"))
    assert sys_entry is not None
    assert isinstance(sys_entry.value, WithExpr)
    assert [item.value.code for item in sys_entry.value.body] == ["ripgrep"]

    report_asset = next(
        a.asset for a in cfg.assets if a.asset.target_filename == "packages.log"
    )
    assert (
        "roboto # from ubuntu:fonts-roboto (claimed by fonts.packages)"
        in report_asset.content
    )
    assert (
        "dejavu_fonts # from arch:ttf-dejavu (claimed by fonts.packages)"
        in report_asset.content
    )


@pytest.mark.nix_eval
def test_fonts_packages_evaluates_in_nixos(
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    mod = Fonts(packages=nix_with_expr("pkgs", [nix_raw("roboto"), nix_raw("inter")]))
    assert_nix_evaluates(mod)
