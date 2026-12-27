"""Aggregate unclaimed host packages into `environment.systemPackages` and `packages.log`.

Runs in `ScannerPhase.LATE` after all module scanners have registered their package
claims so module-managed software is not duplicated. Emits explicit user packages and
keeps pre-installed distro utilities commented out for manual review.
"""

import logging
from typing import Any

from nix_scribe.export.expr import (
    AnnotatedExpr,
    InlineComment,
    nix_annotated,
    nix_raw,
    nix_with_expr,
)
from nix_scribe.lib.asset import Asset
from nix_scribe.lib.claims import ClaimRegistry, PackageClaim
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.packages.models import (
    DiscoveredPackage,
    PackageState,
    ResolvedPackage,
)
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.environment.system_packages import SystemPackages

logger = logging.getLogger(__name__)

system_packages = Scanner(
    "environment.system_packages",
    phase=ScannerPhase.LATE,
)


def _package_provenance(pkg: ResolvedPackage | DiscoveredPackage) -> str:
    orig_name = getattr(pkg, "original_name", pkg.name)
    repo = pkg.repository or ""
    base = f"{repo}:{orig_name}" if repo else orig_name
    if not getattr(pkg, "exact_match", True):
        return f"{base} (project match)"
    return base


def _format_package_report_line(pkg: ResolvedPackage | DiscoveredPackage) -> str:
    return f"{pkg.name} # from {_package_provenance(pkg)}"


def _format_package_item(
    pkg: ResolvedPackage | DiscoveredPackage,
) -> AnnotatedExpr:
    """Formats a package into a Nix expression with inline provenance comment."""
    return nix_annotated(
        nix_raw(pkg.name),
        f"from {_package_provenance(pkg)}",
        inline=True,
    )


def _build_packages_report(
    explicit: list[ResolvedPackage],
    preinstalled: list[ResolvedPackage],
    claimed: list[ResolvedPackage],
    dependencies: list[ResolvedPackage],
    unmapped: list[DiscoveredPackage],
    claims: ClaimRegistry | None = None,
) -> str:
    def format_claimed(p: ResolvedPackage) -> str:
        base = _format_package_report_line(p)
        if claims is not None:
            claimants = sorted(claims.claimed_by(PackageClaim(p.name)))
            if claimants:
                return f"{base} (claimed by {', '.join(claimants)})"
        return base

    sections = [
        (
            "User-installed packages:",
            [_format_package_report_line(p) for p in explicit],
        ),
        (
            "Pre-installed distribution utilities:",
            [_format_package_report_line(p) for p in preinstalled],
        ),
        ("Claimed packages:", [format_claimed(p) for p in claimed]),
        (
            "Excluded dependencies:",
            [_format_package_report_line(p) for p in dependencies],
        ),
        ("Unmapped packages:", [_format_package_report_line(p) for p in unmapped]),
    ]
    report = ["# Package Mapping Report"]
    for title, items in sections:
        if items:
            report.append(f"{title}\n" + "\n".join(f"  {item}" for item in items))
    return "\n\n".join(report) + "\n"


@system_packages.scanner()
def scan(
    context: SystemContext, claims: ClaimRegistry | None = None
) -> SystemPackages | None:
    state: PackageState = context.packages
    if not state.resolved and not state.unmapped:
        return None

    claimed_attrs = (
        {c.attribute for c in claims.of_type(PackageClaim)}
        if claims is not None
        else set()
    )
    packages = [
        pkg for attr, pkg in state.by_attribute.items() if attr not in claimed_attrs
    ]
    explicit = sorted([p for p in packages if p.is_explicit], key=lambda p: p.name)
    preinstalled = sorted(
        [p for p in packages if p.is_preinstalled], key=lambda p: p.name
    )
    claimed = sorted(
        [
            state.by_attribute[attr]
            for attr in claimed_attrs
            if attr in state.by_attribute
        ],
        key=lambda p: p.name,
    )
    dependencies = sorted(
        [p for p in state.packages if p.is_dependency],
        key=lambda p: (p.name, p.original_name),
    )
    unmapped = sorted(state.unmapped, key=lambda p: (p.repository, p.name))

    if not explicit and not preinstalled and not unmapped and not claimed:
        return None

    report = _build_packages_report(
        explicit=explicit,
        preinstalled=preinstalled,
        claimed=claimed,
        dependencies=dependencies,
        unmapped=unmapped,
        claims=claims,
    )

    items: list[Any] = []

    if explicit:
        if preinstalled:
            items.append(InlineComment("User-installed packages"))
        for pkg in explicit:
            items.append(_format_package_item(pkg))

    if preinstalled:
        # Keep pre-installed distro base utilities commented out so systemPackages stays focused on explicit installs.
        prefix = "\n" if explicit else ""
        items.append(
            InlineComment(
                f"{prefix}Pre-installed distribution utilities (commented out by default)"
            )
        )
        for pkg in preinstalled:
            items.append(InlineComment(_format_package_report_line(pkg)))

    mod = SystemPackages()
    mod.add_asset(Asset("packages.log", report))

    if items:
        mod.systemPackages = nix_annotated(
            nix_with_expr("pkgs", items),
            "See packages.log for the full package mapping report and unmapped packages.",
            inline=False,
        )

    return mod
