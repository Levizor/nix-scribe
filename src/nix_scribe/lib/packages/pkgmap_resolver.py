from __future__ import annotations

import logging
from collections import defaultdict
from pathlib import Path

import pkgmap

from nix_scribe.lib.packages.models import DiscoveredPackage, ResolvedPackage
from nix_scribe.lib.packages.resolver import PackageResolver

logger = logging.getLogger(__name__)

pkgmap.set_default_variant("core")


class PkgmapPackageResolver(PackageResolver):
    """Package resolver powered by the pkgmap cross-distribution resolution library."""

    def __init__(
        self,
        db_path: Path | str | None = None,
        variant: pkgmap.DatabaseVariant = "core",
        fallback: bool = True,
    ) -> None:
        self.variant = variant
        pkgmap.set_default_variant(variant)
        self.db_path = Path(db_path) if db_path is not None else None
        self.fallback = fallback
        self._known_repo_matchers: tuple[frozenset[str], frozenset[str]] | None = None

    def _get_known_repo_matchers(self) -> tuple[frozenset[str], frozenset[str]]:
        if self._known_repo_matchers is None:
            try:
                repos = pkgmap.list_repositories(db_path=self.db_path)
                names = frozenset(getattr(r, "name", str(r)) for r in repos)
                # Core DB stores a single snapshot per distro (e.g. fedora_42, ubuntu_27_04),
                # while managers emit base or versioned keys (fedora_45, ubuntu, debian).
                prefixes = frozenset(
                    {
                        *(
                            getattr(r, "family", "")
                            for r in repos
                            if getattr(r, "family", "")
                        ),
                        *(n.split("_", 1)[0] for n in names if n),
                    }
                )
                self._known_repo_matchers = (names, prefixes)
            except Exception as e:
                logger.debug("Failed to list pkgmap repositories: %s", e)
                self._known_repo_matchers = (frozenset(), frozenset())
        return self._known_repo_matchers

    def _to_pkgmap_repo(self, repo: str, fedora_repo: str = "fedora") -> str:
        # Translate distro-native repo IDs to pkgmap/Repology keys inside the resolver
        # so package managers stay independent of pkgmap naming conventions.
        if repo.startswith(("rpmfusion-free", "rpmfusion-nonfree")):
            return f"rpmfusion_{fedora_repo}"
        return repo

    def _is_known_repo(self, repo: str) -> bool:
        names, prefixes = self._get_known_repo_matchers()
        if not names:
            return True
        if repo in names or repo in prefixes:
            return True
        return any(repo.startswith(f"{prefix}_") for prefix in prefixes)

    def _build_resolved(
        self,
        package: DiscoveredPackage,
        match: pkgmap.PackageResolution,
        *,
        exact_match: bool,
    ) -> ResolvedPackage:
        return ResolvedPackage(
            name=match.name,
            original=package,
            category=match.category.value if match.category is not None else None,
            exact_match=exact_match,
        )

    def resolve(self, package: DiscoveredPackage) -> ResolvedPackage | None:
        """Resolves a single DiscoveredPackage into a ResolvedPackage using pkgmap."""
        logger.debug(
            "Resolving package '%s' from repository '%s'",
            package.name,
            package.repository,
        )
        pkgmap_repo = self._to_pkgmap_repo(package.repository)
        use_repo = self._is_known_repo(pkgmap_repo)
        if use_repo:
            match = pkgmap.resolve(
                package=package.name,
                from_repo=pkgmap_repo,
                to_repo="nixpkgs",
                db_path=self.db_path,
                fallback=self.fallback,
            )
            if match is not None:
                return self._build_resolved(package, match, exact_match=True)

        # Third-party repos unknown to pkgmap and unmapped explicit installs fall back
        # to exact Repology project-name lookup (from_repo=None).
        if self.fallback and (not use_repo or package.is_explicit):
            match = pkgmap.resolve(
                package=package.name,
                from_repo=None,
                to_repo="nixpkgs",
                db_path=self.db_path,
            )
            if match is not None:
                return self._build_resolved(package, match, exact_match=False)

        logger.debug(
            "Package '%s:%s' could not be resolved in nixpkgs",
            package.repository,
            package.name,
        )
        return None

    def resolve_many(
        self, packages: list[DiscoveredPackage]
    ) -> tuple[list[ResolvedPackage], list[DiscoveredPackage]]:
        """Resolves a list of DiscoveredPackage instances using batch queries grouped by repository."""
        if not packages:
            return [], []

        fedora_repo = next(
            (
                p.repository
                for p in packages
                if p.repository == "fedora" or p.repository.startswith("fedora_")
            ),
            "fedora",
        )
        by_repo: dict[str, list[DiscoveredPackage]] = defaultdict(list)
        unknown_repo_pkgs: list[DiscoveredPackage] = []
        pkgmap_repo_by_raw: dict[str, str] = {}
        known_flags: dict[str, bool] = {}
        for pkg in packages:
            pkgmap_repo = pkgmap_repo_by_raw.get(pkg.repository)
            if pkgmap_repo is None:
                pkgmap_repo = self._to_pkgmap_repo(pkg.repository, fedora_repo)
                pkgmap_repo_by_raw[pkg.repository] = pkgmap_repo
            is_known = known_flags.get(pkg.repository)
            if is_known is None:
                is_known = self._is_known_repo(pkgmap_repo)
                known_flags[pkg.repository] = is_known
            if is_known:
                by_repo[pkgmap_repo].append(pkg)
            else:
                unknown_repo_pkgs.append(pkg)

        logger.debug(
            "Batch resolving %d packages across %d repositories (%s) via pkgmap",
            len(packages) - len(unknown_repo_pkgs),
            len(by_repo),
            ", ".join(sorted(by_repo.keys())),
        )

        match_map: dict[tuple[str, str], pkgmap.PackageResolution | None] = {}
        for repo, repo_pkgs in by_repo.items():
            names = [p.name for p in repo_pkgs]
            results = pkgmap.resolve_batch(
                packages=names,
                from_repo=repo,
                to_repo="nixpkgs",
                db_path=self.db_path,
                fallback=self.fallback,
            )
            for pkg_name, res in results.items():
                match_map[(repo, pkg_name)] = res
            logger.debug(
                "Batch resolved repository '%s': %d queries executed",
                repo,
                len(names),
            )

        resolved: list[ResolvedPackage] = []
        pending_fallback: list[DiscoveredPackage] = []
        unmapped: list[DiscoveredPackage] = []

        for pkg in packages:
            if not known_flags[pkg.repository]:
                if self.fallback:
                    pending_fallback.append(pkg)
                else:
                    unmapped.append(pkg)
                continue

            match = match_map.get((pkgmap_repo_by_raw[pkg.repository], pkg.name))
            if match is not None:
                resolved.append(self._build_resolved(pkg, match, exact_match=True))
            elif self.fallback and pkg.is_explicit:
                pending_fallback.append(pkg)
            else:
                unmapped.append(pkg)

        if pending_fallback:
            fallback_names = list(dict.fromkeys(p.name for p in pending_fallback))
            logger.debug(
                "Fallback project-name lookup for %d package(s) via pkgmap",
                len(fallback_names),
            )
            fallback_results = pkgmap.resolve_batch(
                packages=fallback_names,
                from_repo=None,
                to_repo="nixpkgs",
                db_path=self.db_path,
            )
            for pkg in pending_fallback:
                fb_match = fallback_results.get(pkg.name)
                if fb_match is not None:
                    resolved.append(
                        self._build_resolved(pkg, fb_match, exact_match=False)
                    )
                else:
                    unmapped.append(pkg)

        logger.debug(
            "Resolution completed: %d mapped to nixpkgs, %d unmapped",
            len(resolved),
            len(unmapped),
        )
        if unmapped:
            unmapped_sample = ", ".join(
                f"{p.repository}:{p.name}" for p in unmapped[:10]
            )
            if len(unmapped) > 10:
                unmapped_sample += f", ... (+{len(unmapped) - 10} more)"
            logger.debug("Unmapped packages sample: %s", unmapped_sample)

        return resolved, unmapped
