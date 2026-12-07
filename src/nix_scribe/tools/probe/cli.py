from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Annotated

import typer

from nix_scribe.tools.probe.models import (
    DEFAULT_MAX_PREVIEW_BYTES,
    DEFAULT_MAX_PREVIEW_LINES,
    ProbeReport,
)
from nix_scribe.tools.probe.providers import DEFAULT_REGISTRY
from nix_scribe.tools.probe.providers.ubuntu import DEFAULT_UBUNTU_RELEASE
from nix_scribe.tools.probe.runner import probe_package
from nix_scribe.tools.probe.ui import RichProbeProgress


def format_probe_text(report: ProbeReport) -> str:
    """Formats a ProbeReport into concise, readable plain text."""
    lines: list[str] = [f"Package: {report.nix_package}", ""]

    for res in report.results:
        pkg_label = res.package or "<unresolved>"
        ver_label = f" ({res.version})" if res.version else ""
        type_label = " [recipe]" if res.source_type == "recipe" else ""
        cache_label = " [cached]" if res.from_cache else ""
        lines.append(
            f"=== {res.distro}: {pkg_label}{ver_label} [{res.resolution_source}]{type_label}{cache_label} ==="
        )
        if res.error:
            lines.append(f"  Error: {res.error}")
            lines.append("")
            continue

        lines.append("  /etc files:")
        if res.etc_files:
            for path in res.etc_files:
                lines.append(f"    - {path}")
        else:
            lines.append("    (none)")

        if res.etc_dirs:
            lines.append("  /etc dirs:")
            for path in res.etc_dirs:
                lines.append(f"    - {path}")

        lines.append("  Systemd units:")
        if res.systemd_units:
            for unit in res.systemd_units:
                alias_str = (
                    f" [aliases: {', '.join(unit.aliases)}]" if unit.aliases else ""
                )
                lines.append(f"    - {unit.name} ({unit.path}){alias_str}")
        else:
            lines.append("    (none)")

        lines.append("  Binaries:")
        if res.binaries:
            for path in res.binaries:
                lines.append(f"    - {path}")
        else:
            lines.append("    (none)")

        if res.script_etc_hints:
            lines.append("  Install script /etc hints (not in static archive):")
            for path in res.script_etc_hints:
                lines.append(f"    - {path}")

        if res.related_packages:
            rel_list = ", ".join(res.related_packages[:15])
            if len(res.related_packages) > 15:
                rel_list += f", ... (+{len(res.related_packages) - 15} more)"
            lines.append(f"  Related packages (same source): {rel_list}")

        if res.is_metapackage or (
            res.source_type == "archive" and not res.etc_files and res.depends
        ):
            pkg_prefix = f"{res.package}-" if res.package else ""
            ordered_deps = sorted(
                res.depends,
                key=lambda d: (0 if pkg_prefix and d.startswith(pkg_prefix) else 1, d),
            )
            dep_list = ", ".join(ordered_deps[:15])
            if len(ordered_deps) > 15:
                dep_list += f", ... (+{len(ordered_deps) - 15} more)"
            if res.is_metapackage:
                lines.append(
                    f"  Metapackage hint: no configs/units/binaries found; direct depends: {dep_list}"
                )
            else:
                lines.append(
                    f"  No /etc files in this package; direct depends: {dep_list}"
                )

        if res.install_script_preview:
            lines.append("  Install script:")
            for script_line in res.install_script_preview.splitlines():
                lines.append(f"    | {script_line}")

        if res.recipe_preview:
            lines.append("  PKGBUILD:")
            for recipe_line in res.recipe_preview.splitlines():
                lines.append(f"    | {recipe_line}")

        if res.config_previews:
            lines.append("  Config previews:")
            for preview in res.config_previews:
                trunc_label = " [truncated]" if preview.truncated else ""
                lines.append(f"    --- {preview.path}{trunc_label} ---")
                for content_line in preview.content.splitlines():
                    lines.append(f"    | {content_line}")

        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def format_probe_json(report: ProbeReport) -> str:
    """Formats a ProbeReport as indented JSON."""
    return json.dumps(dataclasses.asdict(report), indent=2) + "\n"


def _parse_override_pairs(raw_overrides: list[str] | None) -> dict[str, str]:
    parsed: dict[str, str] = {}
    for item in raw_overrides or []:
        if "=" not in item:
            raise typer.BadParameter(f"Invalid --override '{item}': use distro=package")
        distro, pkg = item.split("=", 1)
        distro = distro.strip()
        pkg = pkg.strip()
        if not distro or not pkg:
            raise typer.BadParameter(f"Invalid --override '{item}': use distro=package")
        if distro not in DEFAULT_REGISTRY.names():
            supported = ", ".join(DEFAULT_REGISTRY.names())
            raise typer.BadParameter(
                f"Unsupported distro '{distro}' in --override (supported: {supported})"
            )
        parsed[distro] = pkg
    return parsed


app = typer.Typer(
    add_completion=False,
    help="Inspect package-owned configs, systemd units, and binaries across distribution package archives.",
)


@app.command()
def main(
    package: Annotated[
        str,
        typer.Argument(
            help="Nixpkgs package name to probe (e.g. 'chrony', 'cups', 'nginx')"
        ),
    ],
    ubuntu: Annotated[
        str | None,
        typer.Option("--ubuntu", help="Override Ubuntu package name"),
    ] = None,
    fedora: Annotated[
        str | None,
        typer.Option("--fedora", help="Override Fedora package name"),
    ] = None,
    arch: Annotated[
        str | None,
        typer.Option("--arch", help="Override Arch package name"),
    ] = None,
    aur: Annotated[
        str | None,
        typer.Option("--aur", help="Override AUR package name"),
    ] = None,
    override: Annotated[
        list[str] | None,
        typer.Option(
            "--override",
            help="Generic per-distro override in distro=package format (repeatable)",
        ),
    ] = None,
    distros: Annotated[
        list[str] | None,
        typer.Option(
            "--distro",
            "-d",
            help="Limit probing to specific distros (repeatable: ubuntu, fedora, arch, aur)",
        ),
    ] = None,
    ubuntu_release: Annotated[
        str,
        typer.Option("--ubuntu-release", help="Ubuntu release codename"),
    ] = DEFAULT_UBUNTU_RELEASE,
    fedora_release: Annotated[
        str | None,
        typer.Option(
            "--fedora-release",
            help="Fedora release number (defaults to latest stable release)",
        ),
    ] = None,
    previews: Annotated[
        bool,
        typer.Option(
            "--previews/--no-previews",
            help="Include bounded previews of default /etc config files",
        ),
    ] = True,
    scripts: Annotated[
        bool,
        typer.Option(
            "--scripts/--no-scripts",
            help="Include bounded previews of package install scripts",
        ),
    ] = False,
    max_preview_lines: Annotated[
        int,
        typer.Option("--max-preview-lines", min=1, help="Max lines per config preview"),
    ] = DEFAULT_MAX_PREVIEW_LINES,
    max_preview_bytes: Annotated[
        int,
        typer.Option(
            "--max-preview-bytes", min=64, help="Max bytes per config preview"
        ),
    ] = DEFAULT_MAX_PREVIEW_BYTES,
    force_refresh: Annotated[
        bool,
        typer.Option("--refresh", help="Bypass cached probe reports and repo indices"),
    ] = False,
    json_output: Annotated[
        bool,
        typer.Option("--json", help="Emit JSON output"),
    ] = False,
    output: Annotated[
        Path | None,
        typer.Option("-o", "--output", help="Write report to file instead of stdout"),
    ] = None,
) -> None:
    """Downloads and inspects distribution package archives for a Nixpkgs package."""
    supported = DEFAULT_REGISTRY.names()
    if distros:
        invalid = [d for d in distros if d not in supported]
        if invalid:
            raise typer.BadParameter(
                f"Unsupported distro(s): {', '.join(invalid)} "
                f"(supported: {', '.join(supported)})"
            )

    overrides: dict[str, str | None] = _parse_override_pairs(override)
    for name, value in (
        ("ubuntu", ubuntu),
        ("fedora", fedora),
        ("arch", arch),
        ("aur", aur),
    ):
        if value is not None:
            overrides[name] = value

    with RichProbeProgress() as progress:
        report = probe_package(
            package,
            distros=distros,
            overrides=overrides,
            ubuntu_release=ubuntu_release,
            fedora_release=fedora_release,
            include_previews=previews,
            include_scripts=scripts,
            max_preview_lines=max_preview_lines,
            max_preview_bytes=max_preview_bytes,
            force_refresh=force_refresh,
            progress=progress,
        )

    rendered = format_probe_json(report) if json_output else format_probe_text(report)
    if output is not None:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(rendered, encoding="utf-8")
        typer.echo(f"Wrote {output}", err=True)
    else:
        typer.echo(rendered, nl=False)
