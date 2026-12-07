from __future__ import annotations

import json
import os
import shutil
import subprocess
from collections.abc import Sequence
from pathlib import Path

from nix_scribe.export.ir import OptionPath, parse_option_path

NIXPKGS_ENV_VAR = "NIX_SCRIBE_NIXPKGS_PATH"
DEFAULT_SYSTEM = "x86_64-linux"
DEFAULT_STATE_VERSION = "24.11"


def find_nix_instantiate() -> str:
    """Finds the nix-instantiate binary in PATH or raises RuntimeError."""
    binary = shutil.which("nix-instantiate")
    if binary is None:
        raise RuntimeError("'nix-instantiate' was not found in PATH")
    return binary


def resolve_nixpkgs_path(explicit: str | Path | None = None) -> Path:
    """Resolves a local nixpkgs source directory for eval-config.nix."""
    if explicit is not None:
        candidate = Path(explicit).expanduser().resolve()
        if not (candidate / "nixos" / "lib" / "eval-config.nix").exists():
            raise RuntimeError(
                f"Specified nixpkgs path does not contain nixos/lib/eval-config.nix: {candidate}"
            )
        return candidate

    env_val = os.environ.get(NIXPKGS_ENV_VAR)
    if env_val:
        candidate = Path(env_val).expanduser().resolve()
        if (candidate / "nixos" / "lib" / "eval-config.nix").exists():
            return candidate

    nix_bin = find_nix_instantiate()
    proc = subprocess.run(
        [nix_bin, "--find-file", "nixpkgs"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode == 0:
        found = proc.stdout.strip()
        if found:
            candidate = Path(found).resolve()
            if (candidate / "nixos" / "lib" / "eval-config.nix").exists():
                return candidate

    raise RuntimeError(
        "Could not locate nixpkgs (pass --nixpkgs, set "
        f"{NIXPKGS_ENV_VAR}, or ensure <nixpkgs> is on NIX_PATH)"
    )


def _nix_str(value: str) -> str:
    """Escapes a Python string as a valid Nix string literal."""
    encoded = json.dumps(value)
    return encoded.replace("${", "\\${")


def normalize_option_paths(
    option_paths: Sequence[OptionPath | str] | None,
) -> list[OptionPath]:
    """Converts string or tuple option paths into normalized OptionPath tuples."""
    if not option_paths:
        return []
    result: list[OptionPath] = []
    seen: set[OptionPath] = set()
    for raw in option_paths:
        path = parse_option_path(raw) if isinstance(raw, str) else tuple(raw)
        if path and path not in seen:
            seen.add(path)
            result.append(path)
    return result


def build_eval_expression(
    module_path: Path,
    *,
    nixpkgs_path: Path,
    option_paths: Sequence[OptionPath] = (),
    system: str = DEFAULT_SYSTEM,
    check_toplevel: bool = True,
    state_version: str = DEFAULT_STATE_VERSION,
) -> str:
    """Builds a pure Nix expression that evaluates a NixOS module without building."""
    eval_config_nix = _nix_str(str(nixpkgs_path / "nixos" / "lib" / "eval-config.nix"))
    target_mod = _nix_str(str(module_path.resolve()))
    sys_str = _nix_str(system)
    state_str = _nix_str(state_version)

    nix_path_lists = [
        "[ " + " ".join(_nix_str(seg) for seg in path) + " ]" for path in option_paths
    ]
    paths_literal = "[ " + " ".join(nix_path_lists) + " ]"
    toplevel_expr = (
        "builtins.seq eval.config.system.build.toplevel.drvPath true"
        if check_toplevel
        else "true"
    )

    return f"""
let
  eval = import {eval_config_nix} {{
    system = {sys_str};
    modules = [
      ({{ lib, ... }}: {{
        fileSystems."/" = lib.mkDefault {{ device = "/dev/null"; fsType = "ext4"; }};
        boot.loader.grub.device = lib.mkDefault "nodev";
        system.stateVersion = lib.mkDefault {state_str};
      }})
      (import {target_mod})
    ];
  }};
  lib = eval.pkgs.lib;
  forceVal = depth: v:
    if depth <= 0 then true
    else if v == null
      || builtins.isBool v
      || builtins.isInt v
      || builtins.isFloat v
      || builtins.isString v
      || builtins.isPath v
      || builtins.isFunction v then true
    else if builtins.isList v then
      builtins.all (forceVal (depth - 1)) v
    else if builtins.isAttrs v then
      if lib.isDerivation v then builtins.seq v.name true
      else builtins.all (k: forceVal (depth - 1) v.${{k}}) (builtins.attrNames v)
    else true;
  forcePath = path:
    let
      val = lib.attrByPath path
        (throw ("Option path not found: " + builtins.concatStringsSep "." path))
        eval.config;
    in
      forceVal 6 val;
  failedAssertions = builtins.filter (a: !a.assertion) eval.config.assertions;
  assertionErrors = builtins.concatStringsSep "\\n- " (map (a: a.message) failedAssertions);
in
  if failedAssertions != [] then
    throw ("NixOS assertions failed:\\n- " + assertionErrors)
  else
    (builtins.all forcePath {paths_literal}) && ({toplevel_expr})
""".strip()


def run_nix_instantiate_parse(
    paths: Sequence[Path],
) -> subprocess.CompletedProcess[str]:
    """Runs nix-instantiate --parse on one or more .nix files."""
    nix_bin = find_nix_instantiate()
    return subprocess.run(
        [nix_bin, "--parse", *(str(p) for p in paths)],
        capture_output=True,
        text=True,
        check=False,
    )


def run_nix_instantiate_eval(expr: str) -> subprocess.CompletedProcess[str]:
    """Runs nix-instantiate --eval --strict on a Nix expression."""
    nix_bin = find_nix_instantiate()
    return subprocess.run(
        [nix_bin, "--eval", "--strict", "--expr", expr],
        capture_output=True,
        text=True,
        check=False,
    )
