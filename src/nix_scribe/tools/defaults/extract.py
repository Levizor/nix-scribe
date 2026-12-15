"""Offline extractor for NixOS default option values from pinned nixpkgs.

Evaluates `eval-config.nix` with an empty module list against all option paths
declared by `nix_scribe.modules.nixos` contracts, sanitizing out derivations,
functions, paths, store references, nulls, and empty collections.
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from nix_scribe.export import escape_nix_string
from nix_scribe.export.ir import OptionPath, _values_equal
from nix_scribe.lib.introspection import discover_contracts, inspect_contract
from nix_scribe.tools.eval.nix_expr import (
    DEFAULT_SYSTEM,
    find_nix_instantiate,
    resolve_nixpkgs_path,
)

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


def _nix_path_entry(path: OptionPath) -> str:
    key = escape_nix_string(".".join(path))
    segs = " ".join(escape_nix_string(seg) for seg in path)
    return f"{{ key = {key}; segs = [ {segs} ]; }}"


def build_defaults_expression(
    concrete_paths: Sequence[OptionPath],
    wildcard_paths: Sequence[OptionPath],
    *,
    nixpkgs_path: Path,
    system: str = DEFAULT_SYSTEM,
    max_depth: int = MAX_ATTRSET_DEPTH,
) -> str:
    """Builds a Nix expression extracting JSON-safe defaults for concrete and wildcard paths."""
    eval_config_nix = escape_nix_string(
        str(nixpkgs_path / "nixos" / "lib" / "eval-config.nix")
    )
    sys_str = escape_nix_string(system)
    concrete_lit = "[ " + " ".join(_nix_path_entry(p) for p in concrete_paths) + " ]"
    wildcard_lit = "[ " + " ".join(_nix_path_entry(p) for p in wildcard_paths) + " ]"

    return f"""
let
  eval = import {eval_config_nix} {{
    system = {sys_str};
    modules = [];
  }};
  lib = eval.pkgs.lib;

  sanitizePrim = raw:
    let
      attempt = builtins.tryEval raw;
      v = attempt.value;
    in
      if !attempt.success || v == null then null
      else if builtins.isBool v || builtins.isInt v || builtins.isFloat v then v
      else if builtins.isString v then
        let
          s = builtins.tryEval (builtins.unsafeDiscardStringContext v);
        in
          if !s.success || lib.hasInfix {escape_nix_string(STORE_PREFIX)} s.value then null
          else s.value
      else null;

  sanitize = depth: raw:
    let
      attempt = builtins.tryEval raw;
      v = attempt.value;
    in
      if !attempt.success || v == null then null
      else if builtins.isBool v || builtins.isInt v || builtins.isFloat v || builtins.isString v then
        sanitizePrim v
      else if builtins.isFunction v || builtins.isPath v then
        null
      else if builtins.isList v then
        if v == [] then null
        else
          let
            items = map sanitizePrim v;
          in
            if builtins.all (x: x != null) items then items else null
      else if builtins.isAttrs v then
        if depth <= 0 then null
        else
          let
            isDrv = builtins.tryEval (lib.isDerivation v);
          in
            if !isDrv.success || isDrv.value then null
            else
              let
                names = builtins.tryEval (builtins.attrNames v);
              in
                if !names.success || names.value == [] then null
                else
                  let
                    entries = builtins.foldl' (acc: k:
                      let
                        child = builtins.tryEval (sanitize (depth - 1) v.${{k}});
                      in
                        if child.success && child.value != null then
                          acc // {{ ${{k}} = child.value; }}
                        else
                          acc
                    ) {{}} names.value;
                  in
                    if entries == {{}} then null else entries
      else null;

  resolveConcrete = segs:
    let
      found = builtins.tryEval (lib.attrByPath segs null eval.config);
    in
      if found.success then sanitize {max_depth} found.value else null;

  resolveWildcard = opts: segs:
    if segs == [] then
      let
        hasDef = builtins.tryEval (builtins.isAttrs opts && builtins.hasAttr "default" opts);
      in
        if hasDef.success && hasDef.value then sanitize {max_depth} opts.default
        else null
    else
      let
        head = builtins.head segs;
        tail = builtins.tail segs;
      in
        if head == "<name>" then
          let
            sub = builtins.tryEval (opts.type.getSubOptions []);
          in
            if sub.success then resolveWildcard sub.value tail else null
        else
          let
            hasNext = builtins.tryEval (builtins.isAttrs opts && builtins.hasAttr head opts);
          in
            if hasNext.success && hasNext.value then resolveWildcard opts.${{head}} tail
            else null;

  collectEntries = resolver: entries:
    builtins.foldl' (acc: entry:
      let
        val = resolver entry.segs;
      in
        if val != null then acc // {{ ${{entry.key}} = val; }} else acc
    ) {{}} entries;

  concreteResults = collectEntries resolveConcrete {concrete_lit};
  wildcardResults = collectEntries (resolveWildcard eval.options) {wildcard_lit};
in
  concreteResults // wildcardResults
""".strip()


def run_nix_instantiate_json(expr: str) -> subprocess.CompletedProcess[str]:
    """Runs nix-instantiate --eval --strict --json on a Nix expression."""
    nix_bin = find_nix_instantiate()
    return subprocess.run(
        [nix_bin, "--eval", "--strict", "--json", "--expr", expr],
        capture_output=True,
        text=True,
        check=False,
    )


def extract_nixos_defaults(
    nixpkgs_path: Path | None = None,
    *,
    system: str = DEFAULT_SYSTEM,
) -> dict[str, Any]:
    """Extracts and flattens NixOS default values for all declared nix-scribe contracts."""
    resolved_nixpkgs = resolve_nixpkgs_path(nixpkgs_path)
    concrete_paths, wildcard_paths = collect_contract_option_paths()
    expr = build_defaults_expression(
        concrete_paths,
        wildcard_paths,
        nixpkgs_path=resolved_nixpkgs,
        system=system,
    )
    proc = run_nix_instantiate_json(expr)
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
    return flatten_default_entries(raw)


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
