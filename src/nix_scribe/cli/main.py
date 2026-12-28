import logging
import time
from pathlib import Path
from typing import Annotated

import typer

from nix_scribe.cli.arguments import args
from nix_scribe.cli.logger import setup_logging
from nix_scribe.cli.modules_view import print_modules_table, print_modules_tree
from nix_scribe.cli.ui import (
    RichScanObserver,
    create_scan_progress,
    print_summary,
    prompt_for_sudo,
)
from nix_scribe.export import (
    DefaultsMode,
    ExportOptions,
    ModularizationLevel,
    UnknownExporterError,
    UnknownSecretsHandlerError,
    get_exporter,
    get_secrets_handler,
)
from nix_scribe.lib.loader import (
    PluginLoadError,
    ScannerLoader,
    discover_entry_point_scanners,
)
from nix_scribe.lib.registry import (
    InvalidModuleError,
    ScannerFilter,
    ScannerRegistry,
)
from nix_scribe.nixscribe import NixScribe

app = typer.Typer(
    name="nix-scribe",
    help="Generate nix configuration from existing system",
    add_completion=True,
)


@app.command()
def main(
    root_path: Annotated[
        Path,
        typer.Argument(
            help="Path to the root directory of the system to be scanned",
        ),
    ] = Path("/"),
    output_path: Annotated[
        Path,
        typer.Option("-o", "--output", help="Output path for the configuration"),
    ] = Path("./nix-config"),
    modularization: Annotated[
        int,
        typer.Option(
            "-m",
            "--mod-level",
            min=0,
            max=2,
            help="Level of modularization of the configuration: 0 - single file, 1 - separate modules, 2 - separate components",
        ),
    ] = 0,
    export_format: Annotated[
        str,
        typer.Option(
            "-f",
            "--format",
            help="Configuration export format (e.g. classic, flake, flake-parts)",
        ),
    ] = "classic",
    flat: Annotated[
        bool,
        typer.Option(
            "--flat",
            help="Emit flat dotted option paths instead of folded attribute sets",
        ),
    ] = False,
    defaults: Annotated[
        DefaultsMode,
        typer.Option(
            "--defaults",
            case_sensitive=False,
            help="How to handle options matching NixOS defaults: keep-enable, strip, comment, or keep",
        ),
    ] = DefaultsMode.KEEP_ENABLE,
    secrets: Annotated[
        str,
        typer.Option(
            "--secrets",
            help="Secrets handler for secret options (e.g. redact, strip, include, or registered plugin)",
        ),
    ] = "redact",
    no_comment: Annotated[
        bool,
        typer.Option("--no-comment", help="Don't write comments to the output files"),
    ] = False,
    confirm: Annotated[
        bool, typer.Option("--confirm", help="Don't ask for confirmation")
    ] = False,
    verbosity: Annotated[
        int,
        typer.Option(
            "-v",
            "--verbosity",
            help="Set verbosity level: 0 - silent, 1 - INFO, 2 - DEBUG",
        ),
    ] = 1,
    mod_verbosity: Annotated[
        int | None,
        typer.Option(
            "--mod-verbosity",
            help="Set modules verbosity level: 0 - silent, 1 - INFO, 2 - DEBUG",
        ),
    ] = None,
    enable_module: Annotated[
        list[str] | None,
        typer.Option(
            "-e",
            "--enable-module",
            help="Enable/whitelist specific module(s) (comma-separated or repeated flags)",
        ),
    ] = None,
    disable_module: Annotated[
        list[str] | None,
        typer.Option(
            "-d",
            "--disable-module",
            help="Disable/blacklist specific module(s) (comma-separated or repeated flags)",
        ),
    ] = None,
    only: Annotated[
        list[str] | None,
        typer.Option(
            "--only",
            help="Only run specific module(s) (comma-separated or repeated flags)",
        ),
    ] = None,
    plugin: Annotated[
        list[str] | None,
        typer.Option(
            "-p",
            "--plugin",
            help="Load plugin Python package location or file/directory path (comma-separated or repeated flags)",
        ),
    ] = None,
    list_modules: Annotated[
        bool,
        typer.Option(
            "--list-modules",
            help="List all available modules and their default states, then exit",
        ),
    ] = False,
    list_modules_tree: Annotated[
        bool,
        typer.Option(
            "--list-modules-tree",
            help="List all available modules in a hierarchical tree view, then exit",
        ),
    ] = False,
    log_file: Annotated[
        Path | None,
        typer.Option(
            "--log-file",
            help="Path to write log file (defaults to <output>/nix-scribe.log)",
        ),
    ] = None,
    no_log_file: Annotated[
        bool,
        typer.Option(
            "--no-log-file",
            help="Disable writing log file",
        ),
    ] = False,
):
    args.root_path = root_path
    args.output_path = output_path
    args.modularization = ModularizationLevel(modularization)
    args.format = export_format
    args.flat = flat
    args.defaults_mode = defaults
    args.secrets = secrets
    args.verbosity = verbosity
    args.mod_verbosity = verbosity if mod_verbosity is None else mod_verbosity
    args.no_comment = no_comment
    args.confirm = confirm
    args.enable_modules = enable_module or []
    args.disable_modules = disable_module or []
    args.only_modules = only or []
    args.plugins = ScannerFilter._parse(plugin)
    args.no_log_file = no_log_file
    args.log_file = (
        None if no_log_file else (log_file or (output_path / "nix-scribe.log"))
    )

    console = setup_logging(args.verbosity, args.mod_verbosity, log_file=None)

    loader = ScannerLoader()
    valid_modules = loader.discover()
    log_init = logging.getLogger(__name__)
    try:
        for name, scanner in discover_entry_point_scanners().items():
            if name in valid_modules:
                log_init.warning(
                    "Entry-point scanner '%s' overrides existing scanner.", name
                )
            valid_modules[name] = scanner
    except PluginLoadError as e:
        console.print(f"[bold red]Error:[/] {e}")
        raise typer.Exit(code=1) from e

    for plugin_item in args.plugins:
        try:
            path = Path(plugin_item)
            if "/" in plugin_item or plugin_item.endswith(".py") or path.exists():
                plugin_loader = ScannerLoader(scanners_package=None, path=path)
            else:
                plugin_loader = ScannerLoader(scanners_package=plugin_item)
            for name, scanner in plugin_loader.discover().items():
                if name in valid_modules:
                    log_init.warning(
                        "Plugin scanner '%s' from '%s' overrides existing scanner.",
                        name,
                        plugin_item,
                    )
                valid_modules[name] = scanner
        except (ImportError, FileNotFoundError, PluginLoadError) as e:
            raise typer.BadParameter(
                f"Failed to load plugin '{plugin_item}': {e}"
            ) from e

    filter_spec = ScannerFilter.from_raw(
        enable=args.enable_modules,
        disable=args.disable_modules,
        only=args.only_modules,
    )

    try:
        if list_modules_tree:
            print_modules_tree(console, modules=valid_modules, filter_spec=filter_spec)
            raise typer.Exit(code=0)

        if list_modules:
            print_modules_table(console, modules=valid_modules, filter_spec=filter_spec)
            raise typer.Exit(code=0)

        active_modules = ScannerRegistry().filter(
            modules=valid_modules, filter_spec=filter_spec
        )
        exporter = get_exporter(args.format)
        secrets_handler = get_secrets_handler(args.secrets)

        args.check()

        if not args.no_log_file and args.log_file:
            console = setup_logging(
                args.verbosity, args.mod_verbosity, log_file=args.log_file
            )

        log = logging.getLogger(__name__)
        log.debug(args)

        overall_start = time.perf_counter()
        scribe = NixScribe(
            scanners=active_modules,
            root_path=args.root_path,
            prompt_sudo=lambda scanner, path: prompt_for_sudo(console, scanner, path),
            defaults_mode=args.defaults_mode,
            secrets_handler=secrets_handler,
        )

        with create_scan_progress(console) as progress:
            scan_task = progress.add_task(
                "[bold cyan]Scanning system[/]", total=len(scribe.scanners)
            )
            observer = RichScanObserver(progress, scan_task)
            config = scribe.scan(observer=observer)

        export_options = ExportOptions(
            include_comments=not args.no_comment,
            flat=args.flat,
            modularization=args.modularization,
        )
        log.info("Writing configuration...")
        tree = exporter.export(config, export_options)
        written_files = tree.write(args.output_path)
        log.info(f"Done. Saved configuration to {args.output_path}")

        print_summary(
            console,
            context=scribe.context,
            claims=scribe.state.claims,
            configured=scribe.configured_scanners,
            skipped=scribe.skipped_scanners,
            total_duration=time.perf_counter() - overall_start,
            output_path=args.output_path,
            written_paths=written_files,
            log_file=args.log_file,
            omitted_defaults=len(scribe.stripped_defaults),
            secrets_count=len(scribe.matched_secrets),
            secrets_handler=secrets_handler.name,
        )
    except (InvalidModuleError, UnknownExporterError, UnknownSecretsHandlerError) as e:
        raise typer.BadParameter(str(e)) from e


if __name__ == "__main__":
    app()
