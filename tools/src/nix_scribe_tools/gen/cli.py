from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from nix_scribe_tools.gen.inspect import (
    format_inspection_json,
    format_inspection_text,
    inspect_prefix,
)
from nix_scribe_tools.gen.scaffold import (
    DEFAULT_MIN_SUBMODULE_OPTIONS,
    generate_module_source,
)
from nix_scribe_tools.nixpkgs_data import DEFAULT_CHANNEL, NixpkgsOptionsIndex

app = typer.Typer(
    name="nix-scribe-gen",
    help="Scaffold NixModule contract classes from NixOS options.json.",
    add_completion=False,
)


@app.command()
def main(
    prefix: Annotated[
        str,
        typer.Argument(
            help="NixOS option prefix to scaffold (e.g. virtualisation.docker, boot.tmp)"
        ),
    ],
    output: Annotated[
        Path | None,
        typer.Option("-o", "--output", help="Write generated module to this file path"),
    ] = None,
    class_name: Annotated[
        str | None,
        typer.Option("--class-name", help="Override root NixModule class name"),
    ] = None,
    channel: Annotated[
        str,
        typer.Option("--channel", help="NixOS channel for options.json"),
    ] = DEFAULT_CHANNEL,
    max_depth: Annotated[
        int | None,
        typer.Option("--max-depth", min=1, help="Maximum submodule nesting depth"),
    ] = None,
    min_submodule_options: Annotated[
        int,
        typer.Option(
            "--min-submodule-options",
            min=1,
            help="Minimum leaf options required to emit a separate static submodule class",
        ),
    ] = DEFAULT_MIN_SUBMODULE_OPTIONS,
    comments: Annotated[
        bool,
        typer.Option(
            "--comments/--no-comments",
            help="Include short option descriptions as option comments",
        ),
    ] = False,
    force_refresh: Annotated[
        bool,
        typer.Option("--refresh", help="Force re-downloading options.json"),
    ] = False,
    inspect: Annotated[
        bool,
        typer.Option(
            "--inspect",
            help="Inspect NixOS option metadata and declarations instead of scaffolding code",
        ),
    ] = False,
    json_output: Annotated[
        bool,
        typer.Option(
            "--json",
            help="Emit JSON output (requires --inspect)",
        ),
    ] = False,
) -> None:
    """Generates a NixModule contract or inspects option metadata from NixOS options.json."""
    if json_output and not inspect:
        raise typer.BadParameter("--json can only be used with --inspect")

    index = NixpkgsOptionsIndex.from_channel(channel, force_refresh=force_refresh)
    matched = index.by_prefix(prefix)

    try:
        if inspect:
            report = inspect_prefix(prefix, matched)
            rendered = (
                format_inspection_json(report)
                if json_output
                else format_inspection_text(report)
            )
        else:
            rendered = generate_module_source(
                prefix,
                matched,
                class_name=class_name,
                max_depth=max_depth,
                min_submodule_options=min_submodule_options,
                include_comments=comments,
            )
    except ValueError as e:
        typer.secho(f"Error: {e}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1) from e

    if output is not None:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(rendered, encoding="utf-8")
        typer.echo(f"Wrote {output}")
    else:
        typer.echo(rendered, nl=False)
