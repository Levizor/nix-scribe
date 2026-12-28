import os
from pathlib import Path

import typer
from rich.console import Console
from rich.prompt import Confirm


def validate_paths(
    root_path: Path,
    output_path: Path,
    *,
    auto_confirm: bool = False,
) -> None:
    """Validates target root and output path writability, confirming before overwriting files."""
    if not root_path.exists():
        raise typer.BadParameter(
            f"Root path does not exist: '{root_path}'", param_hint="root_path"
        )
    if not root_path.is_dir():
        raise typer.BadParameter(
            f"Root path is not a directory: '{root_path}'", param_hint="root_path"
        )

    if output_path.exists() and output_path.is_file():
        raise typer.BadParameter(
            f"File exists at specified path: '{output_path}'", param_hint="output_path"
        )

    check_path = output_path
    while not check_path.exists() and check_path.parent != check_path:
        check_path = check_path.parent

    if not os.access(check_path, os.W_OK):
        styled_output = typer.style(
            f"'{output_path}'", fg=typer.colors.YELLOW, bold=True
        )
        raw_cmd = f"'sudo chown -R $USER:$USER {output_path}'"
        styled_cmd = " ".join(
            typer.style(w, fg=typer.colors.CYAN, bold=True) for w in raw_cmd.split(" ")
        )
        raise typer.BadParameter(
            f"Output directory {styled_output} is not writable.\n"
            f"Did you previously run with sudo? Fix permissions with {styled_cmd}.",
            param_hint="output_path",
        )

    has_existing_files = (
        output_path.exists()
        and output_path.is_dir()
        and any(not item.name.startswith(".") for item in output_path.iterdir())
    )
    if has_existing_files and not auto_confirm:
        if not confirm(
            f"[bold yellow]Directory exists at specified output path '{output_path}' and contains files.[/]\nContinue?"
        ):
            raise typer.Exit(code=1)


def confirm(
    text: str,
    default: bool = True,
    console: Console | None = None,
    *,
    auto_confirm: bool = False,
) -> bool:
    """Prompts the user for yes/no confirmation unless auto_confirm is set."""
    if auto_confirm:
        return True
    return Confirm.ask(text, default=default, console=console)
