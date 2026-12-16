"""Offline extractor for NixOS default option values from pinned nixpkgs.

Evaluates `extract.nix` against `eval.options` from `eval-config.nix` with an
empty module list for all concrete option paths declared by
`nix_scribe.modules.nixos` contracts, sanitizing out derivations, functions,
internal module wrappers, paths, store references, nulls, and empty collections.

Why this uses `nix-instantiate` against `eval.options` instead of `options.json`
or `eval.config`:
- `options.json` stores defaults as raw Nix expression text rather than typed
  JSON values, requiring fragile expression parsing.
- Inspecting `eval.options` directly yields native typed values for declared
  defaults (including static submodule sub-options such as `logind.nix`'s
  `settings.Login.KillUserProcesses = false`) while automatically excluding
  `defaultText` expressions, `eval.config` cross-module injections, `apply`
  transforms, and dynamic `<name>` / `*` submodules.
- Evaluating `eval-config.nix` runs dev-only against the pinned
  `$NIX_SCRIBE_NIXPKGS_PATH` offline and emits typed JSON natively; end users
  of `nix-scribe` never invoke Nix and only read the bundled
  `nixos_defaults.json`.
"""

from __future__ import annotations

import json
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from nix_scribe.export.ir import (
    OptionPath,
    _split_dots_outside_quotes,
    _values_equal,
    format_option_path,
    parse_option_path,
)
from nix_scribe.lib.introspection import discover_contracts, inspect_contract
from nix_scribe.tools.eval.nix_expr import (
    DEFAULT_SYSTEM,
    resolve_nixpkgs_path,
    run_nix_instantiate_eval,
)

EXTRACT_NIX_PATH = Path(__file__).resolve().with_name("extract.nix")
DEFAULT_OUTPUT_PATH = (
    Path(__file__).resolve().parents[2] / "data" / "nixos_defaults.json"
)
MAX_ATTRSET_DEPTH = 4
STORE_PREFIX = "/nix/store/"


def collect_contract_option_paths(
    package_name: str = "nix_scribe.modules.nixos",
) -> list[OptionPath]:
    """Collects concrete declared NixOS option paths as segment tuples.

    Uses `parse_option_path` so quoted dotted segments stay intact and skips
    dynamic submodule paths containing `<name>` or `*` segments.
    """
    paths: set[OptionPath] = set()

    for contract_cls in discover_contracts(package_name):
        spec = inspect_contract(contract_cls)
        for raw_path in spec.option_paths:
            if any(
                part in ("<name>", "*") for part in _split_dots_outside_quotes(raw_path)
            ):
                continue
            segments = parse_option_path(raw_path)
            if not segments or "<name>" in segments or "*" in segments:
                continue
            paths.add(segments)

    return sorted(paths)


def is_valid_primitive(value: Any) -> bool:
    """Returns True for JSON primitives that do not reference the Nix store."""
    if isinstance(value, (bool, int, float)):
        return True
    if isinstance(value, str):
        return STORE_PREFIX not in value
    return False


def flatten_default_entries(
    records: Sequence[Mapping[str, Any]],
    *,
    max_depth: int = MAX_ATTRSET_DEPTH,
) -> dict[str, Any]:
    """Flattens `{segs, value}` records into segment-preserving Nix option keys.

    Drops nulls, store paths, and empty collections, flattening nested mappings
    up to `max_depth` and formatting every key via `format_option_path` so
    dotted segments remain quoted.
    """
    flattened: dict[str, Any] = {}

    def _walk(segs: OptionPath, value: Any, depth: int) -> None:
        if value is None:
            return
        if is_valid_primitive(value):
            flattened[format_option_path(segs)] = value
            return
        if isinstance(value, list):
            if value and all(is_valid_primitive(item) for item in value):
                flattened[format_option_path(segs)] = list(value)
            return
        if isinstance(value, Mapping):
            if depth <= 0 or not value:
                return
            for key, child in value.items():
                if not isinstance(key, str) or STORE_PREFIX in key:
                    continue
                _walk((*segs, key), child, depth - 1)

    for record in records:
        raw_segs = record.get("segs")
        if (
            not isinstance(raw_segs, list)
            or not raw_segs
            or not all(isinstance(s, str) and STORE_PREFIX not in s for s in raw_segs)
        ):
            continue
        _walk(tuple(raw_segs), record.get("value"), max_depth)

    return {k: flattened[k] for k in sorted(flattened)}


def build_defaults_spec(
    paths: Sequence[OptionPath],
) -> dict[str, list[list[str]]]:
    """Builds the JSON spec payload consumed by extract.nix."""
    return {"paths": [list(path) for path in paths]}


def extract_nixos_defaults(
    nixpkgs_path: Path | None = None,
    *,
    system: str = DEFAULT_SYSTEM,
    max_depth: int = MAX_ATTRSET_DEPTH,
) -> dict[str, Any]:
    """Extracts and flattens NixOS default values for all declared nix-scribe contracts."""
    resolved_nixpkgs = resolve_nixpkgs_path(nixpkgs_path)
    paths = collect_contract_option_paths()
    spec = build_defaults_spec(paths)

    # Pass option paths via a temp JSON file rather than --argstr so extraction
    # stays clear of OS argv length limits as contracts grow.
    with tempfile.TemporaryDirectory(prefix="nix-scribe-defaults-") as tmp_dir:
        spec_file = Path(tmp_dir) / "spec.json"
        spec_file.write_text(json.dumps(spec), encoding="utf-8")
        proc = run_nix_instantiate_eval(
            file=EXTRACT_NIX_PATH,
            args={"maxDepth": str(max_depth)},
            argstrs={
                "nixpkgs": str(resolved_nixpkgs),
                "system": system,
                "specFile": str(spec_file),
            },
            json_output=True,
        )
    if proc.returncode != 0:
        detail = proc.stderr.strip() or proc.stdout.strip()
        raise RuntimeError(
            f"nix-instantiate failed while extracting defaults:\n{detail}"
        )

    raw = json.loads(proc.stdout)
    if not isinstance(raw, list):
        raise RuntimeError(
            "Expected JSON list from nix-instantiate defaults extraction"
        )
    return flatten_default_entries(raw, max_depth=max_depth)


def format_defaults_json(defaults: Mapping[str, Any]) -> str:
    """Formats extracted defaults as deterministic 2-space indented JSON."""
    ordered = {k: defaults[k] for k in sorted(defaults)}
    return json.dumps(ordered, indent=2, ensure_ascii=False) + "\n"


def diff_defaults(
    expected: Mapping[str, Any],
    actual: Mapping[str, Any],
) -> tuple[list[str], list[str], list[str]]:
    """Compares expected defaults against actual defaults, returning (added, removed, changed)."""
    expected_keys = set(expected)
    actual_keys = set(actual)
    added = sorted(expected_keys - actual_keys)
    removed = sorted(actual_keys - expected_keys)
    changed = sorted(
        k
        for k in (expected_keys & actual_keys)
        if not _values_equal(expected[k], actual[k])
    )
    return added, removed, changed
