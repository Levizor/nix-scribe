from __future__ import annotations

import re

from rich.console import Console
from rich.table import Table
from rich.tree import Tree

from nix_scribe.lib.registry import Scanner, ScannerFilter, ScannerRegistry


def _strip_markup(text: str) -> str:
    """Strips Rich console color/style tags from a string for plain text fallback."""
    return re.sub(r"\[.*?\]", "", text)


def _prepare_module_statuses(
    modules: dict[str, Scanner] | None = None,
    filter_spec: ScannerFilter | None = None,
    enable: list[str] | None = None,
    disable: list[str] | None = None,
    only: list[str] | None = None,
) -> tuple[dict[str, Scanner], dict[str, str]]:
    """Computes Rich status strings for each valid scanner."""
    if modules is None:
        from nix_scribe.lib.loader import ScannerLoader

        target_modules = ScannerLoader().discover()
    else:
        target_modules = modules

    registry = ScannerRegistry()
    spec = filter_spec or ScannerFilter.from_raw(
        enable=enable, disable=disable, only=only
    )
    blacklist = list(registry.default_blacklist)

    registry.validate_patterns(target_modules, filter_spec=spec)

    statuses = {
        name: spec.get_status(
            name,
            not mod.default_enabled or registry.is_match(name, blacklist),
        )
        for name, mod in target_modules.items()
    }
    return target_modules, statuses


def print_modules_table(
    console: Console | None = None,
    modules: dict[str, Scanner] | None = None,
    enable: list[str] | None = None,
    disable: list[str] | None = None,
    only: list[str] | None = None,
    filter_spec: ScannerFilter | None = None,
) -> None:
    """Prints a formatted table of discovered modules and their status using Rich."""
    target_modules, statuses = _prepare_module_statuses(
        modules=modules,
        filter_spec=filter_spec,
        enable=enable,
        disable=disable,
        only=only,
    )

    if console is None:
        console = Console()

    try:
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
    except Exception:
        print("nix-scribe Discovered Modules:")
        print(f"{'Module Name':<35} {'Category':<15} {'Status'}")
        print("-" * 65)
        for name in sorted(target_modules.keys()):
            category = name.split(".")[0]
            print(f"{name:<35} {category:<15} {_strip_markup(statuses[name])}")


def print_modules_tree(
    console: Console | None = None,
    modules: dict[str, Scanner] | None = None,
    enable: list[str] | None = None,
    disable: list[str] | None = None,
    only: list[str] | None = None,
    filter_spec: ScannerFilter | None = None,
) -> None:
    """Prints a hierarchical tree view of discovered modules and their status using Rich."""
    target_modules, statuses = _prepare_module_statuses(
        modules=modules,
        filter_spec=filter_spec,
        enable=enable,
        disable=disable,
        only=only,
    )

    if console is None:
        console = Console()

    try:
        root_tree = Tree("nix-scribe Modules", guide_style="bold bright_blue")
        nodes: dict[str, Tree] = {}

        for name in sorted(target_modules.keys()):
            parts = name.split(".")
            current_tree = root_tree

            for i in range(len(parts) - 1):
                path = ".".join(parts[: i + 1])
                if path not in nodes:
                    nodes[path] = current_tree.add(f"[bold blue]{parts[i]}[/bold blue]")
                current_tree = nodes[path]

            current_tree.add(f"[cyan]{parts[-1]}[/cyan] ({statuses[name]})")

        console.print(root_tree)
    except Exception:
        print("nix-scribe Modules Tree:")
        for name in sorted(target_modules.keys()):
            print(f"  - {name} ({_strip_markup(statuses[name])})")
