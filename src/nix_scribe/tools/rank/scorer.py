from __future__ import annotations

from collections.abc import Sequence

import pkgmap

from nix_scribe.tools.rank.models import ModuleCandidate, RankedModule

CROSS_DISTRO_REPOS: tuple[str, ...] = ("debian", "arch", "fedora")


def resolve_cross_distro(
    candidates: Sequence[ModuleCandidate],
) -> dict[str, dict[str, str | None]]:
    """Batch-resolves candidate packages to Debian, Arch, and Fedora via pkgmap."""
    if not candidates:
        return {}

    pkgmap.set_default_variant("core")
    unique_names = sorted(
        {c.package_name for c in candidates} | {c.leaf_name for c in candidates}
    )

    repo_maps: dict[str, dict[str, str | None]] = {}
    for repo in CROSS_DISTRO_REPOS:
        batch = pkgmap.resolve_batch(
            packages=unique_names,
            from_repo="nixpkgs",
            to_repo=repo,
            fallback=True,
        )
        repo_maps[repo] = {
            name: (res.name if res is not None else None) for name, res in batch.items()
        }

    resolved: dict[str, dict[str, str | None]] = {}
    for cand in candidates:
        per_distro: dict[str, str | None] = {}
        for repo in CROSS_DISTRO_REPOS:
            mapped = repo_maps[repo].get(cand.package_name)
            if mapped is None and cand.leaf_name != cand.package_name:
                mapped = repo_maps[repo].get(cand.leaf_name)
            per_distro[repo] = mapped
        resolved[cand.prefix] = per_distro

    return resolved


def compute_score(
    *,
    debian_pop: float,
    arch_pop: float,
    distro_count: int,
) -> float:
    """Combines Debian popcon, Arch pkgstats, and cross-distro presence into a 0-100 score."""
    base_pop = 0.5 * debian_pop + 0.5 * arch_pop
    cross_distro_factor = 0.5 + 0.5 * (distro_count / len(CROSS_DISTRO_REPOS))
    return round(base_pop * cross_distro_factor, 2)


def score_and_rank(
    candidates: Sequence[ModuleCandidate],
    *,
    distro_mapping: dict[str, dict[str, str | None]],
    debian_popcon: dict[str, float],
    arch_pkgstats: dict[str, float],
    min_distros: int = 1,
) -> list[RankedModule]:
    """Scores, filters, and sorts module candidates by popularity and cross-distro coverage."""
    ranked: list[RankedModule] = []

    for cand in candidates:
        per_distro = distro_mapping.get(cand.prefix, {})
        deb_pkg = per_distro.get("debian")
        arch_pkg = per_distro.get("arch")
        fed_pkg = per_distro.get("fedora")

        distro_count = sum(1 for p in (deb_pkg, arch_pkg, fed_pkg) if p is not None)
        if distro_count < min_distros:
            continue

        deb_pop = debian_popcon.get(deb_pkg, 0.0) if deb_pkg else 0.0
        arch_pop = arch_pkgstats.get(arch_pkg, 0.0) if arch_pkg else 0.0
        score = compute_score(
            debian_pop=deb_pop,
            arch_pop=arch_pop,
            distro_count=distro_count,
        )

        ranked.append(
            RankedModule(
                prefix=cand.prefix,
                category=cand.category,
                package_name=cand.package_name,
                package_source=cand.package_source,
                option_count=cand.option_count,
                has_settings=cand.has_settings,
                debian_package=deb_pkg,
                arch_package=arch_pkg,
                fedora_package=fed_pkg,
                distro_count=distro_count,
                debian_popularity=deb_pop,
                arch_popularity=arch_pop,
                score=score,
            )
        )

    ranked.sort(key=lambda m: (-m.score, -m.distro_count, -m.option_count, m.prefix))
    return ranked
