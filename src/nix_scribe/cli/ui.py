from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from pathlib import Path

from rich import box
from rich.console import Console
from rich.markup import escape as escape_markup
from rich.panel import Panel
from rich.progress import (
    BarColumn,
    MofNCompleteColumn,
    Progress,
    SpinnerColumn,
    TaskID,
    TextColumn,
    TimeElapsedColumn,
)
from rich.table import Table
from rich.tree import Tree

from nix_scribe.cli.arguments import confirm
from nix_scribe.lib.context import format_os_display
from nix_scribe.lib.diagnostics import Diagnostic
from nix_scribe.lib.state import ScanSummary


def create_scan_progress(console: Console) -> Progress:
    """Creates a transient Rich progress bar for system scanning."""
    return Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        MofNCompleteColumn(),
        TimeElapsedColumn(),
        console=console,
        transient=True,
    )


class RichScanObserver:
    """Bridges NixScribe scan progress events to a Rich Progress bar."""

    def __init__(self, progress: Progress, task_id: TaskID) -> None:
        self._progress = progress
        self._task_id = task_id

    def on_scanner_start(self, scanner_name: str) -> None:
        self._progress.update(
            self._task_id,
            description=f"[bold cyan]Scanning system[/] [dim]({scanner_name})[/]",
        )

    def on_scanner_done(self, scanner_name: str) -> None:
        self._progress.advance(self._task_id)


def prompt_for_sudo(
    console: Console,
    path: str | None = None,
    *,
    auto_confirm: bool = False,
) -> bool:
    """Prompts the user once to enable sudo for restricted system files.

    When ``path`` is provided (lazy elevation), names the exact file that hit
    ``PermissionError`` while noting that accepting enables sudo for all
    restricted reads in the scan.
    """
    if path is not None:
        question = (
            f"[bold yellow]Permission denied[/] reading [bold]{escape_markup(path)}[/]. "
            "Enable sudo for restricted system files (e.g. firewall rules, sudoers, boot loader configs)?"
        )
    else:
        question = (
            "[bold yellow]Root privileges recommended[/] to read restricted system files "
            "(e.g. firewall rules, sudoers, boot loader configs). Enable sudo for this scan?"
        )
    try:
        return confirm(
            question,
            console=console,
            default=True,
            auto_confirm=auto_confirm,
        )
    except EOFError:
        return False


def build_prefix_tree(
    title: str,
    items: Iterable[str],
    *,
    split: Callable[[str], tuple[str, ...]],
    join_key: Callable[[tuple[str, ...]], str] = ".".join,
    format_branch: Callable[[str, str], str] = lambda part, _key: (
        f"[bold blue]{part}[/bold blue]"
    ),
    format_leaf: Callable[[str, str], str] = lambda part, _key: part,
    guide_style: str = "dim",
) -> Tree:
    """Builds a sorted Rich Tree by merging items that share leading path segments."""
    tree = Tree(title, guide_style=guide_style)
    nodes: dict[str, Tree] = {}

    for item in sorted(items):
        parts = split(item)
        curr = tree
        for i in range(len(parts) - 1):
            key = join_key(parts[: i + 1])
            if key not in nodes:
                nodes[key] = curr.add(format_branch(parts[i], key))
            curr = nodes[key]
        if item not in nodes:
            nodes[item] = curr.add(format_leaf(parts[-1], item))

    return tree


def build_artifacts_tree(artifact_paths: list[str]) -> Tree | str:
    """Builds a hierarchical Rich tree representation of generated artifacts."""
    if not artifact_paths:
        return "[dim]None[/dim]"

    return build_prefix_tree(
        f"[bold]{len(artifact_paths)} files generated[/bold]",
        artifact_paths,
        split=lambda p: Path(p).parts,
        join_key="/".join,
    )


def build_scanners_tree(configured_names: Sequence[str]) -> Tree | str:
    """Builds a hierarchical Rich tree representation of configured scanner paths."""
    if not configured_names:
        return "[yellow]0 configured[/yellow]"

    configured_set = set(configured_names)
    return build_prefix_tree(
        f"[bold green]{len(configured_names)} configured[/bold green]",
        configured_names,
        split=lambda name: tuple(name.split(".")),
        format_branch=lambda part, key: (
            f"[green]{part}[/green]"
            if key in configured_set
            else f"[bold blue]{part}[/bold blue]"
        ),
        format_leaf=lambda part, _key: f"[green]{part}[/green]",
    )


def _rel_path(path: Path, base: Path) -> str:
    try:
        return str(path.relative_to(base))
    except ValueError:
        return str(path)


def _collapse_permission_warnings(items: Sequence[Diagnostic]) -> list[Diagnostic]:
    """Collapses repeated ``permission.denied`` warnings per scanner for compact summaries.

    A single scanner probing several paths under an unreadable directory (such as
    ``/boot/efi``) would otherwise consume the entire 5-line warning preview and
    hide denials from other scanners. Non-permission warnings pass through intact,
    and verbose mode bypasses collapsing altogether.
    """
    denied_by_source: dict[str, list[Diagnostic]] = {}
    for diag in items:
        if diag.code == "permission.denied":
            denied_by_source.setdefault(diag.source, []).append(diag)

    collapsed: list[Diagnostic] = []
    emitted_sources: set[str] = set()
    for diag in items:
        if diag.code != "permission.denied":
            collapsed.append(diag)
            continue
        if diag.source in emitted_sources:
            continue
        emitted_sources.add(diag.source)
        group = denied_by_source[diag.source]
        if len(group) == 1:
            collapsed.append(diag)
            continue
        extra = len(group) - 1
        noun = "path" if extra == 1 else "paths"
        collapsed.append(
            Diagnostic(
                severity=diag.severity,
                code=diag.code,
                message=f"{diag.message} (+{extra} more {noun})",
                source=diag.source,
                path=diag.path,
                hint=diag.hint,
            )
        )
    return collapsed


def print_summary(
    console: Console,
    summary: ScanSummary,
    *,
    output_path: Path,
    written_paths: list[Path] | None = None,
    log_file: Path | None = None,
    verbose: bool = False,
    use_sudo: bool = False,
) -> None:
    """Renders the end-of-run Rich execution summary panel from a ScanSummary snapshot.

    ``use_sudo`` reflects whether sudo was active by the end of the scan and
    suppresses the ``Re-run with --sudo`` hint when elevation was already enabled.
    """
    grid = Table.grid(padding=(0, 2))
    grid.add_column(style="bold cyan")
    grid.add_column()

    grid.add_row("Target OS:", format_os_display(dict(summary.os_info)))
    grid.add_row("Target Root:", str(summary.root))
    if summary.package_managers is not None:
        pm_label = (
            "Package Managers:"
            if len(summary.package_managers) > 1
            else "Package Manager:"
        )
        pm_name = (
            ", ".join(summary.package_managers)
            if summary.package_managers
            else "[dim]None detected[/dim]"
        )
        grid.add_row(pm_label, pm_name)
    grid.add_row("Elapsed Time:", f"{summary.duration:.2f}s")

    grid.add_row("", "")

    reason = (
        "no non-default configuration"
        if summary.omitted_defaults > 0
        else "no configuration detected"
    )
    status_parts: list[str] = []
    if summary.skipped:
        status_parts.append(f"[dim]{len(summary.skipped)} skipped ({reason})[/dim]")
    if summary.permission_denied:
        status_parts.append(
            f"[yellow]{len(summary.permission_denied)} permission denied[/yellow]"
        )
    if summary.failed:
        suffix = f" ({escape_markup(', '.join(summary.failed))})" if verbose else ""
        status_parts.append(
            f"[bold red]{len(summary.failed)} failed{suffix}[/bold red]"
        )

    if verbose:
        grid.add_row("Scanners:", build_scanners_tree(summary.configured))
        for part in status_parts:
            grid.add_row("", part)
    else:
        configured = (
            f"[bold green]{len(summary.configured)} configured[/bold green]"
            if summary.configured
            else "[yellow]0 configured[/yellow]"
        )
        grid.add_row("Scanners:", ", ".join([configured, *status_parts]))

    if summary.omitted_defaults:
        noun = "option" if summary.omitted_defaults == 1 else "options"
        grid.add_row(
            "",
            f"[dim]{summary.omitted_defaults} default {noun} omitted (use --defaults keep to include)[/dim]",
        )

    if summary.secrets_count:
        n = summary.secrets_count
        noun = "secret" if n == 1 else "secrets"
        secret_msgs = {
            "include": f"[bold yellow]Warning: {n} {noun} included in output — do not commit publicly[/bold yellow]",
            "redact": f"[yellow]{n} {noun} redacted (use --secrets include to include)[/yellow]",
            "strip": f"[dim]{n} {noun} omitted (use --secrets include to include)[/dim]",
        }
        grid.add_row(
            "",
            secret_msgs.get(
                summary.secrets_handler,
                f"[dim]{n} {noun} handled by '{escape_markup(summary.secrets_handler)}'[/dim]",
            ),
        )

    display_warnings = (
        list(summary.warnings)
        if verbose
        else _collapse_permission_warnings(summary.warnings)
    )
    has_permission_warnings = any(
        d.code == "permission.denied" for d in summary.warnings
    )

    diag_sections = [
        (label, items, len(items) if verbose else limit, style, singular, plural)
        for label, items, limit, style, singular, plural in (
            ("Errors:", summary.errors, 10, "bold red", "error", "errors"),
            ("Warnings:", display_warnings, 5, "yellow", "warning", "warnings"),
        )
        if items
    ]
    if diag_sections:
        grid.add_row("", "")
    for label, items, limit, style, singular, plural in diag_sections:
        for idx, diag in enumerate(items[:limit]):
            hint = f" [dim]({escape_markup(diag.hint)})[/dim]" if diag.hint else ""
            grid.add_row(
                label if idx == 0 else "",
                f"[{style}]{escape_markup(diag.source)}:[/{style}] {escape_markup(diag.message)}{hint}",
            )
        if len(items) > limit:
            remaining = len(items) - limit
            noun = singular if remaining == 1 else plural
            grid.add_row("", f"[dim]... (+{remaining} more {noun})[/dim]")
        if label == "Warnings:" and has_permission_warnings and not use_sudo:
            grid.add_row("", "[dim]Re-run with --sudo to read restricted files[/dim]")

    if summary.packages is not None:
        grid.add_row("", "")
        pkg = summary.packages
        grid.add_row(
            "Packages:",
            f"{pkg.resolved} resolved "
            f"([dim]{pkg.explicit} explicit, {pkg.preinstalled} preinstalled[/dim]) • "
            f"{pkg.claimed} claimed • "
            f"{pkg.unmapped} unmapped",
        )

    artifacts = [_rel_path(p, output_path) for p in sorted(written_paths or ())]
    log_display = (
        _rel_path(log_file, output_path) if log_file and log_file.exists() else None
    )
    if log_display and log_display not in artifacts:
        artifacts.append(log_display)

    if artifacts:
        grid.add_row("", "")
        if verbose:
            grid.add_row("Artifacts:", build_artifacts_tree(artifacts))
        else:
            file_noun = "file" if len(artifacts) == 1 else "files"
            incl = f" [dim](incl. {log_display})[/dim]" if log_display else ""
            grid.add_row(
                "Artifacts:",
                f"[bold]{len(artifacts)} {file_noun}[/bold] written to {output_path}{incl}",
            )

    if summary.has_errors:
        title, border_style = (
            "[bold red]✗ nix-scribe generation completed with errors[/bold red]",
            "red",
        )
    elif summary.has_warnings:
        title, border_style = (
            "[bold yellow]⚠ nix-scribe generation complete (with warnings)[/bold yellow]",
            "yellow",
        )
    else:
        title, border_style = (
            "[bold green]✓ nix-scribe generation complete[/bold green]",
            "green",
        )

    console.print(Panel(grid, title=title, border_style=border_style, box=box.ROUNDED))
