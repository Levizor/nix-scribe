from __future__ import annotations

import platform
from pathlib import Path

from rich import box
from rich.console import Console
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
from nix_scribe.lib.claims import ClaimRegistry, PackageClaim
from nix_scribe.lib.context import SystemContext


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

    def on_pause(self) -> None:
        self._progress.stop()

    def on_resume(self) -> None:
        self._progress.start()


def prompt_for_sudo(console: Console, scanner_name: str, path: str) -> bool:
    """Prompts the user interactively to retry a restricted scan with sudo."""
    try:
        return confirm(
            f"[bold yellow]Permission required[/] by [cyan]{scanner_name}[/] to read [dim]{path}[/]. Retry with sudo?",
            console=console,
            default=True,
        )
    except EOFError:
        return False


def build_artifacts_tree(artifact_paths: list[str]) -> Tree | str:
    """Builds a hierarchical Rich tree representation of generated artifacts."""
    if not artifact_paths:
        return "[dim]None[/dim]"

    tree = Tree(
        f"[bold]{len(artifact_paths)} files generated[/bold]",
        guide_style="dim",
    )
    nodes: dict[str, Tree] = {}

    for path_str in sorted(artifact_paths):
        parts = Path(path_str).parts
        curr = tree
        for i in range(len(parts) - 1):
            dir_path = "/".join(parts[: i + 1])
            if dir_path not in nodes:
                nodes[dir_path] = curr.add(f"[bold blue]{parts[i]}[/bold blue]")
            curr = nodes[dir_path]

        curr.add(parts[-1])

    return tree


def build_modules_tree(configured_names: list[str]) -> Tree | str:
    """Builds a hierarchical Rich tree representation of configured module paths."""
    if not configured_names:
        return "[yellow]0 configured[/yellow]"

    tree = Tree(
        f"[bold green]{len(configured_names)} configured[/bold green]",
        guide_style="dim",
    )
    nodes: dict[str, Tree] = {}
    configured_set = set(configured_names)

    for name in sorted(configured_names):
        parts = name.split(".")
        curr = tree
        for i in range(len(parts) - 1):
            path = ".".join(parts[: i + 1])
            if path not in nodes:
                style = "bold blue" if path not in configured_set else "green"
                nodes[path] = curr.add(f"[{style}]{parts[i]}[/{style}]")
            curr = nodes[path]

        full_path = name
        if full_path not in nodes:
            node = curr.add(f"[green]{parts[-1]}[/green]")
            nodes[full_path] = node

    return tree


def print_summary(
    console: Console,
    *,
    context: SystemContext,
    claims: ClaimRegistry | None = None,
    configured: list[str],
    skipped: list[str],
    total_duration: float,
    output_path: Path,
    written_paths: list[Path] | None = None,
    log_file: Path | None = None,
    omitted_defaults: int = 0,
    secrets_count: int = 0,
    secrets_handler: str = "redact",
) -> None:
    """Renders the end-of-run Rich execution summary panel."""
    grid = Table.grid(padding=(0, 2))
    grid.add_column(style="bold cyan")
    grid.add_column()

    os_info = context.os_info
    pretty_name = os_info.get("PRETTY_NAME") or os_info.get("NAME")
    version = os_info.get("VERSION_ID") or os_info.get("VERSION")
    arch = platform.machine()
    if pretty_name:
        version_str = f" {version}" if version and version not in pretty_name else ""
        os_display = f"{pretty_name}{version_str} ({arch})"
    else:
        os_display = arch

    pms = context.package_managers
    if pms:
        pm_label = "Package Managers:" if len(pms) > 1 else "Package Manager:"
        pm_name = ", ".join(pm.name for pm in pms)
    else:
        pm_label = "Package Manager:"
        pm_name = "[dim]None detected[/dim]"

    grid.add_row("Target OS:", os_display)
    grid.add_row("Target Root:", str(context.root))
    grid.add_row(pm_label, pm_name)
    grid.add_row("Elapsed Time:", f"{total_duration:.2f}s")

    grid.add_row("", "")

    grid.add_row("Modules:", build_modules_tree(configured))

    if skipped:
        reason = (
            "no non-default configuration"
            if omitted_defaults > 0
            else "no configuration detected"
        )
        grid.add_row("", f"[dim]{len(skipped)} skipped ({reason})[/dim]")

    if omitted_defaults:
        noun = "option" if omitted_defaults == 1 else "options"
        grid.add_row(
            "",
            f"[dim]{omitted_defaults} default {noun} omitted (use --defaults keep to include)[/dim]",
        )

    if secrets_count:
        noun = "secret" if secrets_count == 1 else "secrets"
        if secrets_handler == "include":
            msg = (
                f"[bold yellow]Warning: {secrets_count} {noun} included in output "
                "— do not commit publicly[/bold yellow]"
            )
        elif secrets_handler == "redact":
            msg = f"[yellow]{secrets_count} {noun} redacted (use --secrets include to include)[/yellow]"
        elif secrets_handler == "strip":
            msg = f"[dim]{secrets_count} {noun} omitted (use --secrets include to include)[/dim]"
        else:
            msg = f"[dim]{secrets_count} {noun} handled by '{secrets_handler}'[/dim]"
        grid.add_row("", msg)

    pkg_state = context._packages
    if pkg_state is not None and (pkg_state.resolved or pkg_state.unmapped):
        grid.add_row("", "")
        explicit = sum(1 for p in pkg_state.resolved if p.is_explicit)
        preinstalled = sum(1 for p in pkg_state.resolved if p.is_preinstalled)
        claimed_count = (
            sum(1 for c in claims.of_type(PackageClaim) if pkg_state.has(c.attribute))
            if claims is not None
            else 0
        )
        pkg_summary = (
            f"{len(pkg_state.resolved)} resolved "
            f"([dim]{explicit} explicit, {preinstalled} preinstalled[/dim]) • "
            f"{claimed_count} claimed • "
            f"{len(pkg_state.unmapped)} unmapped"
        )
        grid.add_row("Packages:", pkg_summary)

    artifacts: list[str] = []
    if written_paths:
        for p in sorted(written_paths):
            try:
                artifacts.append(str(p.relative_to(output_path)))
            except ValueError:
                artifacts.append(str(p))

    if log_file and log_file.exists():
        try:
            log_rel = str(log_file.relative_to(output_path))
            if log_rel not in artifacts:
                artifacts.append(log_rel)
        except ValueError:
            log_str = str(log_file)
            if log_str not in artifacts:
                artifacts.append(log_str)

    if artifacts:
        grid.add_row("", "")
        grid.add_row("Artifacts:", build_artifacts_tree(artifacts))

    panel = Panel(
        grid,
        title="[bold green]✓ nix-scribe generation complete[/bold green]",
        border_style="green",
        box=box.ROUNDED,
    )
    console.print(panel)
