from __future__ import annotations

from nix_scribe.tools.rank.cli import (
    app,
    build_rank_report,
    format_rank_json,
    format_rank_markdown,
    render_rank_table,
)
from nix_scribe.tools.rank.discovery import (
    enumerate_candidates,
    extract_package_name,
    get_implemented_prefixes,
)
from nix_scribe.tools.rank.github_issues import (
    create_module_issue,
    fetch_open_module_issue_prefixes,
    format_module_issue_body,
    format_module_issue_title,
    parse_module_issue_prefix,
)
from nix_scribe.tools.rank.models import (
    DEFAULT_CATEGORIES,
    ModuleCandidate,
    RankedModule,
    RankReport,
)
from nix_scribe.tools.rank.popularity import (
    get_rank_cache_dir,
    load_arch_pkgstats,
    load_debian_popcon,
    parse_debian_popcon,
)
from nix_scribe.tools.rank.scorer import (
    compute_score,
    resolve_cross_distro,
    score_and_rank,
)

__all__ = [
    "DEFAULT_CATEGORIES",
    "ModuleCandidate",
    "RankReport",
    "RankedModule",
    "app",
    "build_rank_report",
    "compute_score",
    "create_module_issue",
    "enumerate_candidates",
    "extract_package_name",
    "fetch_open_module_issue_prefixes",
    "format_module_issue_body",
    "format_module_issue_title",
    "format_rank_json",
    "format_rank_markdown",
    "get_implemented_prefixes",
    "get_rank_cache_dir",
    "load_arch_pkgstats",
    "load_debian_popcon",
    "parse_debian_popcon",
    "parse_module_issue_prefix",
    "render_rank_table",
    "resolve_cross_distro",
    "score_and_rank",
]
