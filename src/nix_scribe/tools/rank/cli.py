from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from nix_scribe.lib.nixpkgs_data import DEFAULT_CHANNEL, NixpkgsOptionsIndex
from nix_scribe.tools.rank.discovery import (
    enumerate_candidates,
    get_implemented_prefixes,
)
from nix_scribe.tools.rank.github_issues import (
    create_module_issue,
    fetch_open_module_issue_prefixes,
)
from nix_scribe.tools.rank.models import DEFAULT_CATEGORIES, RankedModule, RankReport
from nix_scribe.tools.rank.popularity import load_arch_pkgstats, load_debian_popcon
from nix_scribe.tools.rank.scorer import resolve_cross_distro, score_and_rank

app = typer.Typer(
    add_completion=False,
    help="Rank unimplemented NixOS modules by Debian popcon, Arch pkgstats, and cross-distro presence.",
)


def _distro_badges(mod: RankedModule) -> str:
    tags = []
    if mod.debian_package:
        tags.append("deb")
    if mod.arch_package:
        tags.append("arch")
    if mod.fedora_package:
        tags.append("fed")
    return ",".join(tags) if tags else "-"


def format_rank_json(report: RankReport) -> str:
    """Formats a RankReport as indented JSON."""
    return json.dumps(dataclasses.asdict(report), indent=2) + "\n"


def format_rank_markdown(report: RankReport) -> str:
    """Formats a RankReport as a GitHub-flavored Markdown table."""
    lines = [
        "| # | NixOS Module | Package | Score | Deb % | Arch % | Distros | Opts | Settings |",
        "|---:|---|---|---:|---:|---:|---|---:|---|",
    ]
    for idx, mod in enumerate(report.modules, start=1):
        lines.append(
            f"| {idx} | `{mod.prefix}` | `{mod.package_name}` | "
            f"{mod.score:.2f} | {mod.debian_popularity:.1f} | "
            f"{mod.arch_popularity:.1f} | {_distro_badges(mod)} | "
            f"{mod.option_count} | {'yes' if mod.has_settings else 'no'} |"
        )
    return "\n".join(lines) + "\n"


def render_rank_table(report: RankReport, console: Console | None = None) -> None:
    """Prints a formatted Rich table of ranked module candidates."""
    out = console or Console()
    table = Table(
        title=(
            f"Top {len(report.modules)} NixOS Module Candidates "
            f"({report.filtered_count} matched / {report.total_candidates} unimplemented)"
        )
    )
    table.add_column("#", justify="right", style="dim")
    table.add_column("NixOS Module", style="bold cyan", no_wrap=True)
    table.add_column("Package", no_wrap=True)
    table.add_column("Score", justify="right", style="bold green")
    table.add_column("Deb %", justify="right")
    table.add_column("Arch %", justify="right")
    table.add_column("Distros")
    table.add_column("Opts", justify="right")
    table.add_column("Settings")

    for idx, mod in enumerate(report.modules, start=1):
        table.add_row(
            str(idx),
            mod.prefix,
            mod.package_name,
            f"{mod.score:.2f}",
            f"{mod.debian_popularity:.1f}",
            f"{mod.arch_popularity:.1f}",
            _distro_badges(mod),
            str(mod.option_count),
            "yes" if mod.has_settings else "no",
        )
    out.print(table)


def build_rank_report(
    *,
    channel: str = DEFAULT_CHANNEL,
    categories: list[str] | None = None,
    top: int = 30,
    min_distros: int = 1,
    exclude_open_issues: bool = False,
    repo: str | None = None,
    force_refresh: bool = False,
) -> RankReport:
    """Runs discovery, popularity loading, pkgmap resolution, and ranking."""
    active_categories = list(categories) if categories else list(DEFAULT_CATEGORIES)

    excluded = get_implemented_prefixes()
    if exclude_open_issues:
        excluded |= fetch_open_module_issue_prefixes(repo=repo)

    index = NixpkgsOptionsIndex.from_channel(channel, force_refresh=force_refresh)
    candidates = enumerate_candidates(
        index._options,
        categories=active_categories,
        excluded_prefixes=excluded,
    )

    debian_pop = load_debian_popcon(force_refresh=force_refresh)
    arch_pop = load_arch_pkgstats(force_refresh=force_refresh)
    distro_mapping = resolve_cross_distro(candidates)

    ranked = score_and_rank(
        candidates,
        distro_mapping=distro_mapping,
        debian_popcon=debian_pop,
        arch_pkgstats=arch_pop,
        min_distros=min_distros,
    )

    return RankReport(
        channel=channel,
        categories=active_categories,
        total_candidates=len(candidates),
        filtered_count=len(ranked),
        modules=ranked[:top] if top > 0 else ranked,
    )


@app.command()
def main(
    top: Annotated[
        int,
        typer.Option("--top", "-n", min=1, help="Number of top candidates to show"),
    ] = 30,
    categories: Annotated[
        list[str] | None,
        typer.Option(
            "--category",
            "-c",
            help="Filter to specific NixOS categories (repeatable)",
        ),
    ] = None,
    min_distros: Annotated[
        int,
        typer.Option(
            "--min-distros",
            min=0,
            max=3,
            help="Minimum external distros (Debian/Arch/Fedora) required",
        ),
    ] = 1,
    channel: Annotated[
        str,
        typer.Option("--channel", help="NixOS channel for options.json"),
    ] = DEFAULT_CHANNEL,
    exclude_open_issues: Annotated[
        bool,
        typer.Option(
            "--exclude-open-issues",
            help="Exclude prefixes with existing open [Module]: GitHub issues",
        ),
    ] = False,
    create_issues: Annotated[
        bool,
        typer.Option(
            "--create-issues",
            help="Create GitHub [Module]: issues for the displayed candidates via gh",
        ),
    ] = False,
    dry_run: Annotated[
        bool,
        typer.Option(
            "--dry-run",
            help="Preview GitHub issues without creating them (used with --create-issues)",
        ),
    ] = False,
    yes: Annotated[
        bool,
        typer.Option(
            "--yes",
            "-y",
            help="Skip confirmation prompt when using --create-issues",
        ),
    ] = False,
    repo: Annotated[
        str | None,
        typer.Option(
            "--repo",
            help="GitHub repository (owner/name) for gh issue operations",
        ),
    ] = None,
    json_output: Annotated[
        bool,
        typer.Option("--json", help="Emit JSON output"),
    ] = False,
    markdown_output: Annotated[
        bool,
        typer.Option("--markdown", help="Emit Markdown table output"),
    ] = False,
    output: Annotated[
        Path | None,
        typer.Option("-o", "--output", help="Write JSON/Markdown output to file"),
    ] = None,
    force_refresh: Annotated[
        bool,
        typer.Option(
            "--refresh",
            help="Force refreshing cached options.json, popcon, and pkgstats data",
        ),
    ] = False,
) -> None:
    """Ranks unimplemented NixOS modules by popularity and cross-distro presence."""
    if json_output and markdown_output:
        raise typer.BadParameter("--json and --markdown cannot be used together")
    if dry_run and not create_issues:
        raise typer.BadParameter("--dry-run can only be used with --create-issues")

    try:
        report = build_rank_report(
            channel=channel,
            categories=categories,
            top=top,
            min_distros=min_distros,
            exclude_open_issues=exclude_open_issues or create_issues,
            repo=repo,
            force_refresh=force_refresh,
        )
    except RuntimeError as exc:
        typer.secho(f"Error: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1) from None

    if json_output:
        rendered = format_rank_json(report)
        if output is not None:
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(rendered, encoding="utf-8")
            typer.echo(f"Wrote {output}", err=True)
        else:
            typer.echo(rendered, nl=False)
    elif markdown_output:
        rendered = format_rank_markdown(report)
        if output is not None:
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(rendered, encoding="utf-8")
            typer.echo(f"Wrote {output}", err=True)
        else:
            typer.echo(rendered, nl=False)
    else:
        render_rank_table(report)

    if create_issues and report.modules:
        if not dry_run and not yes:
            confirmed = typer.confirm(
                f"Create {len(report.modules)} GitHub [Module]: issue(s)?"
            )
            if not confirmed:
                raise typer.Exit(code=0)
        for mod in report.modules:
            result_line = create_module_issue(mod, repo=repo, dry_run=dry_run)
            typer.echo(result_line)
