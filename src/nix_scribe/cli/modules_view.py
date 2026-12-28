from __future__ import annotations

from rich.console import Console
from rich.table import Table

from nix_scribe.cli.ui import build_prefix_tree
from nix_scribe.lib.registry import Scanner, ScannerFilter


def _prepare_module_statuses(
    modules: dict[str, Scanner] | None = None,
    filter_spec: ScannerFilter | None = None,
) -> tuple[dict[str, Scanner], dict[str, str]]:
    """Computes Rich status strings for each valid scanner."""
    if modules is None:
        from nix_scribe.lib.loader import ScannerLoader

        target_modules = ScannerLoader().discover()
    else:
        target_modules = modules

    spec = filter_spec or ScannerFilter()
    spec.validate_patterns(target_modules)

    statuses = {
        name: spec.get_status(name, not mod.default_enabled)
        for name, mod in target_modules.items()
    }
    return target_modules, statuses


def print_modules_table(
    console: Console | None = None,
    modules: dict[str, Scanner] | None = None,
    filter_spec: ScannerFilter | None = None,
) -> None:
    """Prints a formatted table of discovered modules and their status using Rich."""
    target_modules, statuses = _prepare_module_statuses(
        modules=modules,
        filter_spec=filter_spec,
    )

    if console is None:
        console = Console()

    table = Table(
        title="nix-scribe Discovered Modules",
        show_header=True,
        header_style="bold magenta",
    )
    table.add_column("Module Name", style="cyan")
    table.add_column("Category", style="blue")
    table.add_column("Status", style="bold")

    for name in sorted(target_modules.keys()):
        category = name.split(".")[0]
        table.add_row(name, category, statuses[name])

    console.print(table)


def print_modules_tree(
    console: Console | None = None,
    modules: dict[str, Scanner] | None = None,
    filter_spec: ScannerFilter | None = None,
) -> None:
    """Prints a hierarchical tree view of discovered modules and their status using Rich."""
    target_modules, statuses = _prepare_module_statuses(
        modules=modules,
        filter_spec=filter_spec,
    )

    if console is None:
        console = Console()

    root_tree = build_prefix_tree(
        "nix-scribe Modules",
        target_modules.keys(),
        split=lambda name: tuple(name.split(".")),
        format_leaf=lambda part, key: f"[cyan]{part}[/cyan] ({statuses[key]})",
        guide_style="bold bright_blue",
    )
    console.print(root_tree)
