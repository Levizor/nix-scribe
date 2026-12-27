"""Route font packages from `context.packages` into `fonts.packages`.

Reads resolved package metadata (`category == "font"`, populated by `pkgmap`)
and claims explicit and pre-installed font packages so `environment.systemPackages`
(which runs in `ScannerPhase.LATE`) omits them. Pre-installed distro fonts are
emitted commented out for review, matching `environment.systemPackages`, since
NixOS already enables `fonts.enableDefaultPackages` by default.
"""

from typing import Any

from nix_scribe.export.expr import InlineComment, nix_annotated, nix_raw, nix_with_expr
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.packages.models import ResolvedPackage
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.fonts.packages import Fonts

fonts_packages = Scanner("fonts.packages", phase=ScannerPhase.NORMAL)


def _format_provenance(pkg: ResolvedPackage) -> str:
    base = (
        f"{pkg.repository}:{pkg.original_name}" if pkg.repository else pkg.original_name
    )
    if not pkg.exact_match:
        return f"{base} (project match)"
    return base


def _format_report_line(pkg: ResolvedPackage) -> str:
    return f"{pkg.name} # from {_format_provenance(pkg)}"


@fonts_packages.scanner()
def scan(context: SystemContext) -> Fonts | None:
    font_pkgs = [
        pkg
        for pkg in context.packages.by_attribute.values()
        if pkg.category == "font" and (pkg.is_explicit or pkg.is_preinstalled)
    ]
    explicit = sorted((p for p in font_pkgs if p.is_explicit), key=lambda p: p.name)
    preinstalled = sorted(
        (p for p in font_pkgs if p.is_preinstalled), key=lambda p: p.name
    )
    if not explicit and not preinstalled:
        return None

    items: list[Any] = []
    if explicit:
        if preinstalled:
            items.append(InlineComment("User-installed fonts"))
        for pkg in explicit:
            items.append(
                nix_annotated(
                    nix_raw(pkg.name), f"from {_format_provenance(pkg)}", inline=True
                )
            )

    if preinstalled:
        prefix = "\n" if explicit else ""
        items.append(
            InlineComment(
                f"{prefix}Pre-installed distribution fonts (commented out by default)"
            )
        )
        for pkg in preinstalled:
            items.append(InlineComment(_format_report_line(pkg)))

    mod = Fonts()
    mod.packages = nix_with_expr("pkgs", items)
    for pkg in explicit + preinstalled:
        mod.claim(pkg.name)

    return mod
