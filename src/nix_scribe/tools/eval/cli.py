from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Annotated

import typer

from nix_scribe.tools.eval.models import NixEvalError, NixEvalResult
from nix_scribe.tools.eval.nix_expr import DEFAULT_SYSTEM
from nix_scribe.tools.eval.verifier import verify_nix_file

app = typer.Typer(
    add_completion=False,
    help="Verify rendered NixOS modules or exported config directories via nixpkgs eval-config.nix.",
)


def format_eval_text(result: NixEvalResult) -> str:
    """Formats a NixEvalResult into concise human-readable text."""
    status = "OK" if result.ok else "FAIL"
    lines = [f"[{status}] {result.target} ({result.elapsed_seconds:.2f}s)"]
    if result.nixpkgs:
        lines.append(f"  nixpkgs: {result.nixpkgs}")
    if result.checked_paths:
        lines.append(f"  checked options: {', '.join(result.checked_paths)}")
    if result.error:
        lines.append(f"  error:\n{result.error}")
    return "\n".join(lines) + "\n"


def format_eval_json(result: NixEvalResult) -> str:
    """Formats a NixEvalResult as indented JSON."""
    return json.dumps(dataclasses.asdict(result), indent=2) + "\n"


@app.command()
def main(
    target: Annotated[
        Path,
        typer.Argument(
            help="Path to a .nix module file or exported NixOS configuration directory"
        ),
    ],
    entry: Annotated[
        str,
        typer.Option(
            "--entry",
            help="Entry .nix file name when TARGET is a directory",
        ),
    ] = "configuration.nix",
    options: Annotated[
        list[str] | None,
        typer.Option(
            "--option",
            help="Option path to force-evaluate (repeatable, e.g. services.openssh.enable)",
        ),
    ] = None,
    system: Annotated[
        str,
        typer.Option("--system", help="Target NixOS system platform"),
    ] = DEFAULT_SYSTEM,
    nixpkgs: Annotated[
        Path | None,
        typer.Option(
            "--nixpkgs",
            help="Path to nixpkgs source directory (defaults to NIX_SCRIBE_NIXPKGS_PATH or <nixpkgs>)",
        ),
    ] = None,
    toplevel: Annotated[
        bool,
        typer.Option(
            "--toplevel/--no-toplevel",
            help="Force evaluation of system.build.toplevel.drvPath (no derivations built)",
        ),
    ] = True,
    syntax_only: Annotated[
        bool,
        typer.Option(
            "--syntax-only",
            help="Only validate Nix syntax with nix-instantiate --parse",
        ),
    ] = False,
    json_output: Annotated[
        bool,
        typer.Option("--json", help="Emit JSON output"),
    ] = False,
) -> None:
    """Evaluates a generated .nix file or directory against NixOS without building derivations."""
    try:
        result = verify_nix_file(
            target,
            entry=entry,
            option_paths=options,
            system=system,
            check_toplevel=toplevel,
            syntax_only=syntax_only,
            nixpkgs=nixpkgs,
        )
    except (NixEvalError, RuntimeError) as exc:
        err_msg = (
            exc.stderr if isinstance(exc, NixEvalError) and exc.stderr else str(exc)
        )
        failed = NixEvalResult(ok=False, target=str(target), error=err_msg)
        rendered = format_eval_json(failed) if json_output else format_eval_text(failed)
        typer.echo(rendered, nl=False, err=not json_output)
        raise typer.Exit(code=1) from None

    rendered = format_eval_json(result) if json_output else format_eval_text(result)
    typer.echo(rendered, nl=False)
