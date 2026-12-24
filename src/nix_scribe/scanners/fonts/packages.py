"""Route font packages from `context.packages` into `fonts.packages`.

Reads resolved package metadata (`category == "font"`, populated by `pkgmap`)
and claims explicit user-installed font packages so `environment.systemPackages`
(which runs in `ScannerPhase.LATE`) omits them. Pre-installed distro fonts are
skipped because NixOS enables `fonts.enableDefaultPackages` by default.
"""

from nix_scribe.export.expr import nix_annotated, nix_raw, nix_with_expr
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.packages.models import ResolvedPackage
from nix_scribe.lib.registry import Scanner, ScannerPhase
from nix_scribe.modules.nixos.fonts.packages import Fonts

fonts_packages = Scanner("fonts.packages", phase=ScannerPhase.NORMAL)


def _format_provenance(pkg: ResolvedPackage) -> str:
    return (
        f"{pkg.repository}:{pkg.original_name}" if pkg.repository else pkg.original_name
    )


@fonts_packages.scanner()
def scan(context: SystemContext) -> Fonts | None:
    font_pkgs = sorted(
        (
            pkg
            for pkg in context.packages.by_attribute.values()
            if pkg.is_explicit and pkg.category == "font"
        ),
        key=lambda p: p.name,
    )
    if not font_pkgs:
        return None

    mod = Fonts()
    items = [
        nix_annotated(nix_raw(pkg.name), f"from {_format_provenance(pkg)}", inline=True)
        for pkg in font_pkgs
    ]
    mod.packages = nix_with_expr("pkgs", items)
    for pkg in font_pkgs:
        mod.claim(pkg.name)

    return mod
