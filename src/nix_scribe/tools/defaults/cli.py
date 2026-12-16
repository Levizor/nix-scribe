from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated

import typer

from nix_scribe.tools.defaults.extract import (
    DEFAULT_OUTPUT_PATH,
    diff_defaults,
    extract_nixos_defaults,
    format_defaults_json,
)
from nix_scribe.tools.eval.nix_expr import DEFAULT_SYSTEM

app = typer.Typer(
    add_completion=False,
    help="Generate or verify bundled NixOS option defaults from pinned nixpkgs.",
)


@app.command()
def main(
    output: Annotated[
        Path,
        typer.Option(
            "--output",
            "-o",
            help="Target JSON file path for extracted defaults",
        ),
    ] = DEFAULT_OUTPUT_PATH,
    check: Annotated[
        bool,
        typer.Option(
            "--check",
            help="Verify existing defaults JSON matches freshly extracted defaults without writing",
        ),
    ] = False,
    nixpkgs: Annotated[
        Path | None,
        typer.Option(
            "--nixpkgs",
            help="Path to nixpkgs source directory (defaults to NIX_SCRIBE_NIXPKGS_PATH or <nixpkgs>)",
        ),
    ] = None,
    system: Annotated[
        str,
        typer.Option("--system", help="Target NixOS system platform"),
    ] = DEFAULT_SYSTEM,
) -> None:
    """Extracts NixOS default values for declared nix-scribe options."""
    try:
        generated = extract_nixos_defaults(nixpkgs, system=system)
    except RuntimeError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from None

    rendered = format_defaults_json(generated)

    if check:
        if not output.exists():
            typer.echo(f"Defaults file does not exist: {output}", err=True)
            raise typer.Exit(code=1)
        try:
            existing_raw = output.read_text(encoding="utf-8")
            existing = json.loads(existing_raw)
        except (OSError, json.JSONDecodeError) as exc:
            typer.echo(
                f"Failed to read existing defaults file {output}: {exc}", err=True
            )
            raise typer.Exit(code=1) from None

        if not isinstance(existing, dict):
            typer.echo(
                f"Existing defaults file must contain a JSON object: {output}",
                err=True,
            )
            raise typer.Exit(code=1)

        added, removed, changed = diff_defaults(generated, existing)
        if added or removed or changed:
            typer.echo(f"Defaults file is out of sync with nixpkgs: {output}", err=True)
            for key in added:
                typer.echo(f"  + {key}: {generated[key]!r}", err=True)
            for key in removed:
                typer.echo(f"  - {key}: {existing[key]!r}", err=True)
            for key in changed:
                typer.echo(
                    f"  ~ {key}: {existing[key]!r} -> {generated[key]!r}",
                    err=True,
                )
            raise typer.Exit(code=1)

        if existing_raw != rendered:
            typer.echo(
                f"Defaults file formatting differs from canonical output: {output}",
                err=True,
            )
            raise typer.Exit(code=1)

        typer.echo(f"OK: {output} is in sync ({len(generated)} defaults)")
        return

    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(rendered, encoding="utf-8")
    typer.echo(f"Wrote {len(generated)} NixOS defaults to {output}")
