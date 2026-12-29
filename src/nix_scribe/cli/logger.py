import logging
from pathlib import Path

from rich.console import Console
from rich.logging import RichHandler


class RichColorFormatter(logging.Formatter):
    """
    Wraps log messages in Rich color tags based on the log level.
    """

    def format(self, record):
        msg = super().format(record)
        if record.levelno >= logging.ERROR:
            return f"[red]{msg}[/]"
        elif record.levelno >= logging.WARNING:
            return f"[yellow]{msg}[/]"
        return msg


class ModuleNameFilter(logging.Filter):
    """
    Injects a short_name attribute into log records
    Transforms 'nix_scribe.scanners.boot.kernel' or 'nix_scribe.modules.boot.kernel' -> 'boot.kernel'
    """

    def filter(self, record: logging.LogRecord) -> bool | logging.LogRecord:
        name = record.name
        for marker in (".scanners.", ".modules."):
            idx = name.find(marker)
            if idx != -1:
                record.short_name = name[idx + len(marker) :]
                return True

        record.short_name = name
        return True


def get_level(leveln: int):
    level = logging.INFO
    if leveln <= 0:
        level = logging.ERROR
    elif leveln >= 2:
        level = logging.DEBUG
    return level


def _clear_handlers(target: logging.Logger) -> None:
    """Closes and removes all attached handlers so repeated setup calls do not leak FDs."""
    for handler in list(target.handlers):
        target.removeHandler(handler)
        handler.close()


def attach_log_file(log_file: Path) -> logging.FileHandler:
    """Attaches a DEBUG plain-text FileHandler to the root logger."""
    log_path = Path(log_file)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    file_handler = logging.FileHandler(log_path, mode="w")
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(
        logging.Formatter("%(levelname)-7s [%(name)s] %(message)s")
    )
    logging.root.addHandler(file_handler)
    return file_handler


def setup_logging(
    verbosity: int = 1, mod_verbosity: int = 1, log_file: Path | None = None
):
    """
    Configures split logging:
        - Root: File logging
        - core: nix-scribe console logging
        - mod: modules console logging
    verbosity: 0 = Silent (Error only), 1 = Info (Default), 2 = Debug
    log_file: optional path to write plain text logs
    """
    console = Console(stderr=True)

    core_level = get_level(verbosity)
    mod_level = get_level(mod_verbosity)

    _clear_handlers(logging.root)
    logging.root.setLevel(logging.DEBUG)
    if log_file:
        attach_log_file(log_file)

    show_core_debug = verbosity >= 2
    show_mod_debug = mod_verbosity >= 2

    # Core logger
    core_logger = logging.getLogger("nix_scribe")
    core_logger.setLevel(logging.DEBUG)
    core_logger.propagate = True
    _clear_handlers(core_logger)

    core_console = RichHandler(
        console=console,
        rich_tracebacks=True,
        markup=True,
        show_time=False,
        show_level=show_core_debug,
        show_path=show_core_debug,
    )
    core_console.setLevel(core_level)
    # Keep scanner/module records off core_console so they are not printed twice
    # and --scanner-verbosity 0 silences them while still propagating to the root file handler.
    core_console.addFilter(
        lambda record: not record.name.startswith(
            ("nix_scribe.scanners", "nix_scribe.modules")
        )
    )
    core_console.setFormatter(RichColorFormatter("%(message)s"))
    core_logger.addHandler(core_console)

    # Scanners & Modules loggers
    mod_console = RichHandler(
        console=console,
        rich_tracebacks=True,
        markup=True,
        show_time=False,
        show_level=show_mod_debug,
        show_path=show_mod_debug,
    )
    mod_console.setLevel(mod_level)
    mod_console.addFilter(ModuleNameFilter())
    mod_console.setFormatter(
        RichColorFormatter("[grey50]%(short_name)s[/]: %(message)s")
    )

    for logger_name in ("nix_scribe.scanners", "nix_scribe.modules"):
        mod_logger = logging.getLogger(logger_name)
        mod_logger.setLevel(logging.DEBUG)
        mod_logger.propagate = True
        _clear_handlers(mod_logger)
        mod_logger.addHandler(mod_console)

    return console
