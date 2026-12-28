from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pkgmap

from nix_scribe_tools.probe.analyzer import analyze_archive
from nix_scribe_tools.probe.cache import (
    get_probe_cache_dir,
    load_cached_distro_result,
    probe_cache_path,
    save_cached_distro_result,
)
from nix_scribe_tools.probe.models import (
    DEFAULT_MAX_PREVIEW_BYTES,
    DEFAULT_MAX_PREVIEW_LINES,
    DistroProbeResult,
    HttpGet,
    ProbeReport,
)
from nix_scribe_tools.probe.providers import (
    DEFAULT_REGISTRY,
    DistroProvider,
    ProbeContext,
    ProviderRegistry,
)
from nix_scribe_tools.probe.providers.ubuntu import DEFAULT_UBUNTU_RELEASE
from nix_scribe_tools.probe.ui import ProbeProgress


def resolve_distro_packages(
    nix_package: str,
    distros: list[str],
    overrides: dict[str, str | None] | None = None,
    *,
    registry: ProviderRegistry = DEFAULT_REGISTRY,
) -> dict[str, tuple[str | None, str, str]]:
    """Resolves a Nixpkgs package name to (pkg_name, source, effective_provider) per distro."""
    overrides = overrides or {}
    db_path = pkgmap.get_database_path(variant="core")
    resolved: dict[str, tuple[str | None, str, str]] = {}

    for distro in distros:
        provider = registry.get(distro)
        manual = overrides.get(distro)
        if manual:
            resolved[distro] = (manual, "override", provider.name)
            continue

        match = pkgmap.resolve(
            package=nix_package,
            from_repo="nixpkgs",
            to_repo=provider.pkgmap_repo,
            db_path=db_path,
            fallback=True,
        )
        if match is not None:
            resolved[distro] = (match.name, "pkgmap", provider.name)
            continue

        if provider.fallback_provider is not None:
            fallback = registry.get(provider.fallback_provider)
            fb_override = overrides.get(fallback.name)
            if fb_override:
                resolved[distro] = (
                    fb_override,
                    f"override:{fallback.name}",
                    fallback.name,
                )
                continue
            fb_match = pkgmap.resolve(
                package=nix_package,
                from_repo="nixpkgs",
                to_repo=fallback.pkgmap_repo,
                db_path=db_path,
                fallback=True,
            )
            if fb_match is not None:
                resolved[distro] = (
                    fb_match.name,
                    f"pkgmap:{fallback.name}",
                    fallback.name,
                )
                continue

        resolved[distro] = (None, "unresolved", provider.name)

    return resolved


def probe_distro_package(
    distro: str,
    package: str,
    *,
    resolution_source: str = "pkgmap",
    cache_dir: Path | None = None,
    provider_options: dict[str, Any] | None = None,
    include_previews: bool = True,
    include_scripts: bool = False,
    max_preview_lines: int = DEFAULT_MAX_PREVIEW_LINES,
    max_preview_bytes: int = DEFAULT_MAX_PREVIEW_BYTES,
    force_refresh: bool = False,
    http_get: HttpGet | None = None,
    progress: ProbeProgress | None = None,
    registry: ProviderRegistry = DEFAULT_REGISTRY,
) -> DistroProbeResult:
    """Probes a single distribution package via its registered provider, with local caching."""
    provider: DistroProvider = registry.get(distro)
    resolved_cache = cache_dir if cache_dir is not None else get_probe_cache_dir()
    active_progress = progress if progress is not None else ProbeProgress()
    options = dict(provider_options or {})

    cache_path = probe_cache_path(
        resolved_cache,
        provider.name,
        package,
        scope=provider.cache_scope(options),
    )
    cached = load_cached_distro_result(
        cache_path,
        resolution_source=resolution_source,
        include_previews=include_previews,
        include_scripts=include_scripts,
        max_preview_lines=max_preview_lines,
        max_preview_bytes=max_preview_bytes,
        force_refresh=force_refresh,
    )
    if cached is not None:
        return cached

    ctx = ProbeContext(
        cache_dir=resolved_cache,
        force_refresh=force_refresh,
        options=options,
        http_get=http_get,
        progress=active_progress,
    )
    active_progress.set_status(f"Probing {provider.name}: {package}...")

    effective_provider = provider
    effective_source = resolution_source
    try:
        try:
            version, contents = provider.fetch_and_parse(package, ctx)
        except LookupError:
            if provider.fallback_provider is None:
                raise
            fallback = registry.get(provider.fallback_provider)
            fb_cache_path = probe_cache_path(
                resolved_cache,
                fallback.name,
                package,
                scope=fallback.cache_scope(options),
            )
            fb_cached = load_cached_distro_result(
                fb_cache_path,
                resolution_source=f"{resolution_source}:{fallback.name}",
                include_previews=include_previews,
                include_scripts=include_scripts,
                max_preview_lines=max_preview_lines,
                max_preview_bytes=max_preview_bytes,
                force_refresh=force_refresh,
            )
            if fb_cached is not None:
                return fb_cached
            active_progress.set_status(
                f"Falling back to {fallback.name} for {package}..."
            )
            version, contents = fallback.fetch_and_parse(package, ctx)
            effective_provider = fallback
            effective_source = f"{resolution_source}:{fallback.name}"
            cache_path = fb_cache_path

        result = analyze_archive(
            contents,
            distro=effective_provider.name,
            package=package,
            version=version,
            resolution_source=effective_source,
            include_previews=include_previews,
            include_scripts=include_scripts,
            max_preview_lines=max_preview_lines,
            max_preview_bytes=max_preview_bytes,
        )
    except Exception as exc:
        return DistroProbeResult(
            distro=effective_provider.name,
            package=package,
            resolution_source=effective_source,
            error=str(exc),
        )

    save_cached_distro_result(
        cache_path,
        result,
        include_previews=include_previews,
        include_scripts=include_scripts,
        max_preview_lines=max_preview_lines,
        max_preview_bytes=max_preview_bytes,
    )
    return result


def probe_package(
    nix_package: str,
    *,
    distros: list[str] | None = None,
    overrides: dict[str, str | None] | None = None,
    cache_dir: Path | None = None,
    ubuntu_release: str = DEFAULT_UBUNTU_RELEASE,
    fedora_release: str | None = None,
    include_previews: bool = True,
    include_scripts: bool = False,
    max_preview_lines: int = DEFAULT_MAX_PREVIEW_LINES,
    max_preview_bytes: int = DEFAULT_MAX_PREVIEW_BYTES,
    force_refresh: bool = False,
    http_get: HttpGet | None = None,
    progress: ProbeProgress | None = None,
    registry: ProviderRegistry = DEFAULT_REGISTRY,
) -> ProbeReport:
    """Resolves and probes a Nixpkgs package across the requested distributions."""
    raw_distros = list(distros) if distros else registry.default_names()
    target_distros = list(dict.fromkeys(raw_distros))
    for d in target_distros:
        registry.get(d)

    resolved = resolve_distro_packages(
        nix_package, target_distros, overrides=overrides, registry=registry
    )
    provider_options = {
        "ubuntu_release": ubuntu_release,
        "fedora_release": fedora_release,
    }
    active_progress = progress if progress is not None else ProbeProgress()

    results_by_distro: dict[str, DistroProbeResult] = {}
    pending: list[tuple[str, str, str, str]] = []
    for distro in target_distros:
        pkg_name, source, effective_provider = resolved[distro]
        if pkg_name is None:
            results_by_distro[distro] = DistroProbeResult(
                distro=distro,
                package=None,
                resolution_source=source,
                error=(
                    f"Could not resolve '{nix_package}' for {distro} via pkgmap "
                    f"(pass --override {distro}=<pkg> to override)"
                ),
            )
            continue
        pending.append((distro, pkg_name, source, effective_provider))

    def _run_one(item: tuple[str, str, str, str]) -> tuple[str, DistroProbeResult]:
        distro, pkg_name, source, effective_provider = item
        with active_progress.scope(
            f"Probing {effective_provider}: {pkg_name}..."
        ) as scoped_progress:
            res = probe_distro_package(
                effective_provider,
                pkg_name,
                resolution_source=source,
                cache_dir=cache_dir,
                provider_options=provider_options,
                include_previews=include_previews,
                include_scripts=include_scripts,
                max_preview_lines=max_preview_lines,
                max_preview_bytes=max_preview_bytes,
                force_refresh=force_refresh,
                http_get=http_get,
                progress=scoped_progress,
                registry=registry,
            )
        return distro, res

    if len(pending) <= 1:
        for item in pending:
            distro, res = _run_one(item)
            results_by_distro[distro] = res
    else:
        with ThreadPoolExecutor(max_workers=len(pending)) as pool:
            for distro, res in pool.map(_run_one, pending):
                results_by_distro[distro] = res

    results = [results_by_distro[d] for d in target_distros]
    return ProbeReport(nix_package=nix_package, results=results)
