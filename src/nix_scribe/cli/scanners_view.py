from __future__ import annotations

from rich.console import Console
from rich.table import Table

from nix_scribe.cli.ui import build_prefix_tree
from nix_scribe.lib.scanner import Scanner, ScannerFilter


def _prepare_scanner_statuses(
    scanners: dict[str, Scanner] | None = None,
    filter_spec: ScannerFilter | None = None,
) -> tuple[dict[str, Scanner], dict[str, str]]:
    """Computes Rich status strings for each valid scanner."""
    if scanners is None:
        from nix_scribe.lib.loader import ScannerLoader

        target_scanners = ScannerLoader().discover()
    else:
        target_scanners = scanners

    spec = filter_spec or ScannerFilter()
    spec.validate_patterns(target_scanners)

    statuses = {
        name: spec.get_status(name, not scanner.default_enabled)
        for name, scanner in target_scanners.items()
    }
    return target_scanners, statuses


def print_scanners_table(
    console: Console | None = None,
    scanners: dict[str, Scanner] | None = None,
    filter_spec: ScannerFilter | None = None,
) -> None:
    """Prints a formatted table of discovered scanners and their status using Rich."""
    target_scanners, statuses = _prepare_scanner_statuses(
        scanners=scanners,
        filter_spec=filter_spec,
    )

    if console is None:
        console = Console()

    table = Table(
        title="nix-scribe Discovered Scanners",
        show_header=True,
        header_style="bold magenta",
    )
    table.add_column("Scanner Name", style="cyan")
    table.add_column("Category", style="blue")
    table.add_column("Status", style="bold")

    for name in sorted(target_scanners.keys()):
        category = name.split(".")[0]
        table.add_row(name, category, statuses[name])

    console.print(table)


def print_scanners_tree(
    console: Console | None = None,
    scanners: dict[str, Scanner] | None = None,
    filter_spec: ScannerFilter | None = None,
) -> None:
    """Prints a hierarchical tree view of discovered scanners and their status using Rich."""
    target_scanners, statuses = _prepare_scanner_statuses(
        scanners=scanners,
        filter_spec=filter_spec,
    )

    if console is None:
        console = Console()

    root_tree = build_prefix_tree(
        "nix-scribe Scanners",
        target_scanners.keys(),
        split=lambda name: tuple(name.split(".")),
        format_leaf=lambda part, key: f"[cyan]{part}[/cyan] ({statuses[key]})",
        guide_style="bold bright_blue",
    )
    console.print(root_tree)
