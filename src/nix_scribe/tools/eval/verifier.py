from __future__ import annotations

import shutil
import tempfile
import time
from collections.abc import Sequence
from pathlib import Path

from nix_scribe.export.classic import ClassicExporter
from nix_scribe.export.exporter import (
    ConfigExporter,
    ExportOptions,
    ModularizationLevel,
)
from nix_scribe.export.file_tree import FileTree
from nix_scribe.export.ir import OptionPath, SystemConfiguration, format_option_path
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.nix_module import NixModule
from nix_scribe.tools.eval.models import NixEvalError, NixEvalResult
from nix_scribe.tools.eval.nix_expr import (
    DEFAULT_SYSTEM,
    build_eval_expression,
    normalize_option_paths,
    resolve_nixpkgs_path,
    run_nix_instantiate_eval,
    run_nix_instantiate_parse,
)

HARDWARE_CONFIG_NAME = "hardware-configuration.nix"
HARDWARE_STUB_CONTENT = "{ ... }: {}\n"


def check_nix_syntax(target: Path) -> list[Path]:
    """Validates Nix syntax for a single .nix file or all .nix files in a directory."""
    if not target.exists():
        raise NixEvalError(f"Path does not exist: {target}", target=str(target))

    if target.is_dir():
        nix_files = sorted(target.rglob("*.nix"))
        if not nix_files:
            raise NixEvalError(
                f"No .nix files found under directory: {target}", target=str(target)
            )
    else:
        nix_files = [target]

    proc = run_nix_instantiate_parse(nix_files)
    if proc.returncode != 0:
        err = proc.stderr.strip() or proc.stdout.strip()
        raise NixEvalError(
            f"Nix syntax check failed for {target}:\n{err}",
            target=str(target),
            stderr=err,
            returncode=proc.returncode,
        )
    return nix_files


def _prepare_eval_directory(source_dir: Path, work_dir: Path, entry: str) -> Path:
    dest = work_dir / "config"
    shutil.copytree(source_dir, dest)
    entry_path = dest / entry
    if not entry_path.exists():
        raise NixEvalError(
            f"Entry module '{entry}' not found in {source_dir}",
            target=str(source_dir),
        )
    hw_path = dest / HARDWARE_CONFIG_NAME
    if not hw_path.exists():
        entry_text = entry_path.read_text(encoding="utf-8", errors="replace")
        if HARDWARE_CONFIG_NAME in entry_text:
            hw_path.write_text(HARDWARE_STUB_CONTENT, encoding="utf-8")
    return entry_path


def verify_nix_file(
    target: Path,
    *,
    entry: str = "configuration.nix",
    option_paths: Sequence[OptionPath | str] | None = None,
    system: str = DEFAULT_SYSTEM,
    check_toplevel: bool = True,
    syntax_only: bool = False,
    nixpkgs: str | Path | None = None,
) -> NixEvalResult:
    """Evaluates a .nix module file or exported config directory against NixOS."""
    start = time.perf_counter()
    if not target.exists():
        raise NixEvalError(f"Path does not exist: {target}", target=str(target))

    check_nix_syntax(target)
    if syntax_only:
        return NixEvalResult(
            ok=True,
            target=str(target),
            elapsed_seconds=time.perf_counter() - start,
        )

    nixpkgs_path = resolve_nixpkgs_path(nixpkgs)
    normalized_paths = normalize_option_paths(option_paths)

    with tempfile.TemporaryDirectory(prefix="nix-scribe-eval-") as tmp:
        if target.is_dir():
            module_path = _prepare_eval_directory(target, Path(tmp), entry)
        else:
            module_path = target.resolve()

        expr = build_eval_expression(
            module_path,
            nixpkgs_path=nixpkgs_path,
            option_paths=normalized_paths,
            system=system,
            check_toplevel=check_toplevel,
        )
        proc = run_nix_instantiate_eval(expr)

    elapsed = time.perf_counter() - start
    if proc.returncode != 0:
        err = proc.stderr.strip() or proc.stdout.strip()
        raise NixEvalError(
            f"NixOS evaluation failed for {target}:\n{err}",
            target=str(target),
            stderr=err,
            returncode=proc.returncode,
        )

    return NixEvalResult(
        ok=True,
        target=str(target),
        nixpkgs=str(nixpkgs_path),
        checked_paths=[format_option_path(p) for p in normalized_paths],
        elapsed_seconds=elapsed,
    )


def verify_file_tree(
    tree: FileTree,
    *,
    entry: str = "configuration.nix",
    option_paths: Sequence[OptionPath | str] | None = None,
    system: str = DEFAULT_SYSTEM,
    check_toplevel: bool = True,
    syntax_only: bool = False,
    nixpkgs: str | Path | None = None,
) -> NixEvalResult:
    """Writes a rendered FileTree (with companion assets) to a temp dir and evaluates it."""
    with tempfile.TemporaryDirectory(prefix="nix-scribe-tree-") as tmp:
        root = Path(tmp) / "exported"
        tree.write(root)
        return verify_nix_file(
            root,
            entry=entry,
            option_paths=option_paths,
            system=system,
            check_toplevel=check_toplevel,
            syntax_only=syntax_only,
            nixpkgs=nixpkgs,
        )


def verify_system_configuration(
    config: SystemConfiguration,
    *,
    exporter: ConfigExporter | None = None,
    export_options: ExportOptions | None = None,
    entry: str = "configuration.nix",
    system: str = DEFAULT_SYSTEM,
    check_toplevel: bool = True,
    syntax_only: bool = False,
    nixpkgs: str | Path | None = None,
) -> NixEvalResult:
    """Exports a SystemConfiguration and verifies it against NixOS eval-config.nix."""
    active_exporter = exporter or ClassicExporter()
    active_options = export_options or ExportOptions(
        modularization=ModularizationLevel.SINGLE_FILE
    )
    tree = active_exporter.export(config, active_options)
    option_paths = [record.path for record in config]
    return verify_file_tree(
        tree,
        entry=entry,
        option_paths=option_paths,
        system=system,
        check_toplevel=check_toplevel,
        syntax_only=syntax_only,
        nixpkgs=nixpkgs,
    )


def verify_nix_module(
    module: NixModule,
    *,
    exporter: ConfigExporter | None = None,
    export_options: ExportOptions | None = None,
    system: str = DEFAULT_SYSTEM,
    check_toplevel: bool = True,
    syntax_only: bool = False,
    nixpkgs: str | Path | None = None,
) -> NixEvalResult:
    """Emits a NixModule contract to a rendered FileTree and verifies it against NixOS."""
    config = emit_config(
        module,
        source=module.__class__.__name__,
        prefix=module.prefix,
    )
    return verify_system_configuration(
        config,
        exporter=exporter,
        export_options=export_options,
        system=system,
        check_toplevel=check_toplevel,
        syntax_only=syntax_only,
        nixpkgs=nixpkgs,
    )
