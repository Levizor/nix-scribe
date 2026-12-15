from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path

from nix_scribe.export import escape_nix_string
from nix_scribe.export.ir import OptionPath, parse_option_path

NIXPKGS_ENV_VAR = "NIX_SCRIBE_NIXPKGS_PATH"
DEFAULT_SYSTEM = "x86_64-linux"

# Minimal lib.mkDefault stubs required for pure eval-config.nix evaluation:
# - fileSystems."/": satisfies NixOS root-filesystem assertion.
# - boot.loader.grub.device: satisfies bootable-system assertion when testing
#   modules that do not configure a bootloader.
# - system.stateVersion: suppresses "system.stateVersion is not set" warnings.
_NIXOS_EVAL_STUB_TEMPLATE = """\
({{ lib, ... }}: {{
        fileSystems."/" = lib.mkDefault {{ device = "/dev/null"; fsType = "ext4"; }};
        boot.loader.grub.device = lib.mkDefault "nodev";
        system.stateVersion = lib.mkDefault {state_version_expr};
      }})"""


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
    state_version: str | None = None,
) -> str:
    """Builds a pure Nix expression that evaluates a NixOS module without building.

    The generated expression evaluates `<nixpkgs>/nixos/lib/eval-config.nix` with
    `_NIXOS_EVAL_STUB_TEMPLATE` (using `lib.mkDefault` so user-defined values take
    precedence) and the target module:

    - Checks `eval.config.assertions` and throws a formatted message if any fail.
    - Uses a bounded `forceVal` helper instead of `builtins.deepSeq`, because NixOS
      option values can contain derivations (`pkgs.*`, `environment.etc.*.source`)
      and recursive attrsets (`pkgs`, `passthru`) where `deepSeq` causes excessive
      or infinite evaluation.
    - `forceVal` recursively forces primitives, lists, and plain attrsets up to
      depth 6 to trigger NixOS typechecking, validates `builtins.pathExists` on
      path literals so missing assets fail even when `check_toplevel=False`, and
      stops at `lib.isDerivation v` by forcing only `v.name` (verifying package
      attributes resolve without building derivations).
    - Forces each path in `option_paths` via `forcePath`, and optionally forces
      `eval.config.system.build.toplevel.drvPath` when `check_toplevel=True`.
    """
    eval_config_nix = escape_nix_string(
        str(nixpkgs_path / "nixos" / "lib" / "eval-config.nix")
    )
    target_mod = escape_nix_string(str(module_path.resolve()))
    sys_str = escape_nix_string(system)
    state_version_expr = (
        escape_nix_string(state_version)
        if state_version is not None
        else "lib.trivial.release"
    )
    stub_module = _NIXOS_EVAL_STUB_TEMPLATE.format(
        state_version_expr=state_version_expr
    )

    nix_path_lists = [
        "[ " + " ".join(escape_nix_string(seg) for seg in path) + " ]"
        for path in option_paths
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
      {stub_module}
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
      || builtins.isFunction v then true
    else if builtins.isPath v then
      if builtins.pathExists v then true
      else throw ("Referenced path does not exist: " + toString v)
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


def run_nix_instantiate_eval(
    expr: str | None = None,
    *,
    file: Path | None = None,
    args: Mapping[str, str] | None = None,
    argstrs: Mapping[str, str] | None = None,
    json_output: bool = False,
) -> subprocess.CompletedProcess[str]:
    """Runs nix-instantiate --eval --strict on a Nix expression or .nix file."""
    if (expr is None) == (file is None):
        raise ValueError("Specify exactly one of 'expr' or 'file'")

    nix_bin = find_nix_instantiate()
    cmd = [nix_bin, "--eval", "--strict"]
    if json_output:
        cmd.append("--json")
    if args:
        for name, value in args.items():
            cmd.extend(["--arg", name, value])
    if argstrs:
        for name, value in argstrs.items():
            cmd.extend(["--argstr", name, value])
    if expr is not None:
        cmd.extend(["--expr", expr])
    else:
        assert file is not None
        cmd.append(str(file))

    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        check=False,
    )
