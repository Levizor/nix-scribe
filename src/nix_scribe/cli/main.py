import logging
import os
import time
from collections.abc import Callable
from importlib.metadata import PackageNotFoundError, version as pkg_version
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.progress import Progress

from nix_scribe.cli.arguments import validate_paths
from nix_scribe.cli.logger import attach_log_file, setup_logging
from nix_scribe.cli.scanners_view import print_scanners_table, print_scanners_tree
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
from nix_scribe.lib.scanner import (
    InvalidScannerError,
    ScannerFilter,
)
from nix_scribe.lib.target_fs import verify_sudo
from nix_scribe.nixscribe import NixScribe

app = typer.Typer(
    name="nix-scribe",
    help="Generate nix configuration from existing system",
    add_completion=True,
)


def _version_callback(value: bool) -> None:
    if not value:
        return
    try:
        installed_version = pkg_version("nix-scribe-py")
    except PackageNotFoundError:
        installed_version = "unknown"
    typer.echo(f"nix-scribe {installed_version}")
    raise typer.Exit()


def _resolve_sudo(
    console: Console,
    *,
    sudo: bool | None,
    auto_confirm: bool,
    on_pause: Callable[[], None] | None = None,
    on_resume: Callable[[], None] | None = None,
) -> tuple[bool, Callable[[str], bool] | None]:
    """Resolves upfront sudo or returns a single-shot lazy elevation callback.

    - Already root (``euid == 0``) or ``--no-sudo``: returns ``(False, None)``.
    - ``--sudo``: verifies credentials upfront before scanning starts.
    - Default (``sudo=None``): returns a lazy callback invoked by ``TargetFS``
      on the first ``PermissionError``, pausing the live progress bar while
      prompting and authenticating. ``auto_confirm`` (``--confirm``) skips only
      nix-scribe's yes/no confirmation, never ``sudo -v`` password auth.
    """
    # Return use_sudo=False for root so TargetFS never shells out to `sudo -n`
    # when already privileged (e.g. minimal root containers without sudo).
    if os.geteuid() == 0 or sudo is False:
        return False, None

    log = logging.getLogger(__name__)
    if sudo is True:
        if verify_sudo():
            log.info("Sudo privileges acquired.")
            return True, None
        log.warning("Sudo authentication failed; continuing without sudo.")
        return False, None

    def request_sudo(path: str) -> bool:
        if on_pause is not None:
            on_pause()
        try:
            if not prompt_for_sudo(console, path, auto_confirm=auto_confirm):
                log.info("Continuing scan without sudo.")
                return False
            if verify_sudo():
                log.info("Sudo privileges acquired.")
                return True
            log.warning("Sudo authentication failed; continuing without sudo.")
            return False
        finally:
            if on_resume is not None:
                on_resume()

    return False, request_sudo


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
        bool,
        typer.Option(
            "--confirm",
            help="Don't ask for confirmation (still allows sudo password prompts unless --no-sudo is set)",
        ),
    ] = False,
    sudo: Annotated[
        bool | None,
        typer.Option(
            "--sudo/--no-sudo",
            help="Enable or disable sudo for restricted files (defaults to prompting once on first permission denial)",
        ),
    ] = None,
    strict: Annotated[
        bool,
        typer.Option(
            "--strict",
            help="Exit with non-zero status on warnings or permission denials as well as errors",
        ),
    ] = False,
    verbosity: Annotated[
        int,
        typer.Option(
            "-v",
            "--verbosity",
            help="Set verbosity level: 0 - silent, 1 - INFO, 2 - DEBUG",
        ),
    ] = 1,
    scanner_verbosity: Annotated[
        int | None,
        typer.Option(
            "--scanner-verbosity",
            help="Set scanners verbosity level: 0 - silent, 1 - INFO, 2 - DEBUG",
        ),
    ] = None,
    enable_scanner: Annotated[
        list[str] | None,
        typer.Option(
            "-e",
            "--enable-scanner",
            help="Enable/whitelist specific scanner(s) (comma-separated or repeated flags)",
        ),
    ] = None,
    disable_scanner: Annotated[
        list[str] | None,
        typer.Option(
            "-d",
            "--disable-scanner",
            help="Disable/blacklist specific scanner(s) (comma-separated or repeated flags)",
        ),
    ] = None,
    only: Annotated[
        list[str] | None,
        typer.Option(
            "--only",
            help="Only run specific scanner(s) (comma-separated or repeated flags)",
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
    list_scanners: Annotated[
        bool,
        typer.Option(
            "--list-scanners",
            help="List all available scanners and their default states, then exit",
        ),
    ] = False,
    list_scanners_tree: Annotated[
        bool,
        typer.Option(
            "--list-scanners-tree",
            help="List all available scanners in a hierarchical tree view, then exit",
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
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            callback=_version_callback,
            is_eager=True,
            help="Show the version and exit",
        ),
    ] = False,
):
    mod_level = ModularizationLevel(modularization)
    resolved_scanner_verbosity = (
        verbosity if scanner_verbosity is None else scanner_verbosity
    )
    plugins = ScannerFilter._parse(plugin)
    resolved_log_file = (
        None if no_log_file else (log_file or (output_path / "nix-scribe.log"))
    )

    console = setup_logging(verbosity, resolved_scanner_verbosity, log_file=None)

    loader = ScannerLoader()
    valid_scanners = loader.discover()
    log_init = logging.getLogger(__name__)
    try:
        for name, scanner in discover_entry_point_scanners().items():
            if name in valid_scanners:
                log_init.warning(
                    "Entry-point scanner '%s' overrides existing scanner.", name
                )
            valid_scanners[name] = scanner
    except PluginLoadError as e:
        console.print(f"[bold red]Error:[/] {e}")
        raise typer.Exit(code=1) from e

    for plugin_item in plugins:
        try:
            path = Path(plugin_item)
            if "/" in plugin_item or plugin_item.endswith(".py") or path.exists():
                plugin_loader = ScannerLoader(scanners_package=None, path=path)
            else:
                plugin_loader = ScannerLoader(scanners_package=plugin_item)
            for name, scanner in plugin_loader.discover().items():
                if name in valid_scanners:
                    log_init.warning(
                        "Plugin scanner '%s' from '%s' overrides existing scanner.",
                        name,
                        plugin_item,
                    )
                valid_scanners[name] = scanner
        except (ImportError, FileNotFoundError, PluginLoadError) as e:
            raise typer.BadParameter(
                f"Failed to load plugin '{plugin_item}': {e}"
            ) from e

    filter_spec = ScannerFilter.from_raw(
        enable=enable_scanner,
        disable=disable_scanner,
        only=only,
    )

    try:
        if list_scanners_tree:
            print_scanners_tree(
                console, scanners=valid_scanners, filter_spec=filter_spec
            )
            raise typer.Exit(code=0)

        if list_scanners:
            print_scanners_table(
                console, scanners=valid_scanners, filter_spec=filter_spec
            )
            raise typer.Exit(code=0)

        active_scanners = filter_spec.filter(valid_scanners)
        exporter = get_exporter(export_format)
        secrets_handler = get_secrets_handler(secrets)

        validate_paths(root_path, output_path, auto_confirm=confirm)

        # Attach the file handler only after path validation succeeds so aborted runs leave no log file.
        if resolved_log_file is not None:
            attach_log_file(resolved_log_file)

        log = logging.getLogger(__name__)
        log.debug(
            "Options: root=%s output=%s format=%s mod_level=%s defaults=%s secrets=%s",
            root_path,
            output_path,
            export_format,
            mod_level,
            defaults,
            secrets,
        )

        active_progress: Progress | None = None
        use_sudo, on_sudo_needed = _resolve_sudo(
            console,
            sudo=sudo,
            auto_confirm=confirm,
            on_pause=lambda: (
                active_progress.stop() if active_progress is not None else None
            ),
            on_resume=lambda: (
                active_progress.start() if active_progress is not None else None
            ),
        )

        overall_start = time.perf_counter()
        scribe = NixScribe(
            scanners=active_scanners,
            root_path=root_path,
            use_sudo=use_sudo,
            on_sudo_needed=on_sudo_needed,
            defaults_mode=defaults,
            secrets_handler=secrets_handler,
        )

        with create_scan_progress(console) as progress:
            active_progress = progress
            try:
                scan_task = progress.add_task(
                    "[bold cyan]Scanning system[/]", total=len(scribe.scanners)
                )
                observer = RichScanObserver(progress, scan_task)
                config = scribe.scan(observer=observer)
            finally:
                active_progress = None

        export_options = ExportOptions(
            include_comments=not no_comment,
            flat=flat,
            modularization=mod_level,
        )
        log.info("Writing configuration...")
        tree = exporter.export(config, export_options)
        written_files = tree.write(output_path)
        log.info(f"Done. Saved configuration to {output_path}")

        summary = scribe.build_summary(duration=time.perf_counter() - overall_start)
        # Read live use_sudo from the context because lazy elevation may flip it mid-scan;
        # use_sudo is intentionally False for root (to avoid spawning `sudo -n`), so check
        # euid == 0 here to suppress the "Re-run with --sudo" hint when already root.
        print_summary(
            console,
            summary,
            output_path=output_path,
            written_paths=written_files,
            log_file=resolved_log_file,
            verbose=verbosity >= 2,
            use_sudo=scribe.context.use_sudo or os.geteuid() == 0,
        )

        if summary.has_errors:
            raise typer.Exit(code=1)
        if strict and summary.has_warnings:
            raise typer.Exit(code=1)
    except (
        InvalidScannerError,
        UnknownExporterError,
        UnknownSecretsHandlerError,
    ) as e:
        raise typer.BadParameter(str(e)) from e


if __name__ == "__main__":
    app()
