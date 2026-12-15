"""Offline extractor for NixOS default option values from pinned nixpkgs.

Evaluates `extract.nix` against `eval-config.nix` with an empty module list for
all option paths declared by `nix_scribe.modules.nixos` contracts, sanitizing
out derivations, functions, paths, store references, nulls, and empty
collections.

Why this uses `nix-instantiate` against `eval-config.nix` instead of
`options.json`:
- `options.json` only inspects `options = { ... }` declarations and misses
  defaults defined in `config = { ... }` (e.g. `journald.nix`'s
  `Audit = lib.mkOptionDefault "keep"`) as well as sub-option defaults inside
  freeform submodules (e.g. `logind.nix`'s
  `settings.Login.KillUserProcesses = false`).
- `options.json` stores defaults as raw Nix expression text rather than typed
  JSON values.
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

from nix_scribe.export.ir import OptionPath, _values_equal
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
) -> tuple[list[OptionPath], list[OptionPath]]:
    """Collects declared NixOS option paths split into concrete and <name> wildcard paths."""
    concrete: set[OptionPath] = set()
    wildcards: set[OptionPath] = set()

    for contract_cls in discover_contracts(package_name):
        spec = inspect_contract(contract_cls)
        for raw_path in spec.option_paths:
            segments = tuple(seg for seg in raw_path.split(".") if seg)
            if not segments or "*" in segments:
                continue
            if "<name>" in segments:
                wildcards.add(segments)
            else:
                concrete.add(segments)

    return sorted(concrete), sorted(wildcards)


def is_valid_primitive(value: Any) -> bool:
    """Returns True for JSON primitives that do not reference the Nix store."""
    if isinstance(value, (bool, int, float)):
        return True
    if isinstance(value, str):
        return STORE_PREFIX not in value
    return False


def flatten_default_entries(
    raw: Mapping[str, Any],
    *,
    max_depth: int = MAX_ATTRSET_DEPTH,
) -> dict[str, Any]:
    """Flattens plain attrsets up to max_depth and drops nulls, store paths, and empty collections."""
    flattened: dict[str, Any] = {}

    def _walk(prefix: str, value: Any, depth: int) -> None:
        if value is None:
            return
        if is_valid_primitive(value):
            flattened[prefix] = value
            return
        if isinstance(value, list):
            if value and all(is_valid_primitive(item) for item in value):
                flattened[prefix] = list(value)
            return
        if isinstance(value, Mapping):
            if depth <= 0 or not value:
                return
            for key, child in value.items():
                if not isinstance(key, str) or STORE_PREFIX in key:
                    continue
                _walk(f"{prefix}.{key}", child, depth - 1)

    for key, val in raw.items():
        if not isinstance(key, str) or STORE_PREFIX in key:
            continue
        _walk(key, val, max_depth)

    return {k: flattened[k] for k in sorted(flattened)}


def build_defaults_spec(
    concrete_paths: Sequence[OptionPath],
    wildcard_paths: Sequence[OptionPath],
) -> dict[str, list[list[str]]]:
    """Builds the JSON spec payload consumed by extract.nix."""
    return {
        "concrete": [list(path) for path in concrete_paths],
        "wildcard": [list(path) for path in wildcard_paths],
    }


def extract_nixos_defaults(
    nixpkgs_path: Path | None = None,
    *,
    system: str = DEFAULT_SYSTEM,
    max_depth: int = MAX_ATTRSET_DEPTH,
) -> dict[str, Any]:
    """Extracts and flattens NixOS default values for all declared nix-scribe contracts."""
    resolved_nixpkgs = resolve_nixpkgs_path(nixpkgs_path)
    concrete_paths, wildcard_paths = collect_contract_option_paths()
    spec = build_defaults_spec(concrete_paths, wildcard_paths)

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
    if not isinstance(raw, dict):
        raise RuntimeError(
            "Expected JSON object from nix-instantiate defaults extraction"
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
