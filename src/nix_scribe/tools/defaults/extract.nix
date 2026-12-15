# Extracts JSON-safe NixOS option defaults directly from eval-config.nix.
#
# Uses nix-instantiate against eval-config.nix instead of options.json because:
# - options.json only inspects `options = { ... }` declarations and misses
#   defaults set in `config = { ... }` (e.g. journald.nix's
#   `Audit = lib.mkOptionDefault "keep"`) and sub-option defaults inside
#   freeform submodules (e.g. logind.nix's `settings.Login.KillUserProcesses = false`).
# - options.json stores default values as raw Nix expression text rather than
#   typed JSON values.
# - This dev-only extractor runs offline against pinned $NIX_SCRIBE_NIXPKGS_PATH
#   and emits typed JSON natively; nix-scribe users never invoke Nix at runtime.
{
  nixpkgs,
  specFile,
  system ? "x86_64-linux",
  maxDepth ? 4,
}:
let
  eval = import (nixpkgs + "/nixos/lib/eval-config.nix") {
    inherit system;
    modules = [ ];
  };
  lib = eval.pkgs.lib;
  spec = builtins.fromJSON (builtins.readFile specFile);
  storePrefix = "/nix/store/";

  sanitizePrim =
    raw:
    let
      attempt = builtins.tryEval raw;
      v = attempt.value;
    in
    if !attempt.success || v == null then
      null
    else if builtins.isBool v || builtins.isInt v || builtins.isFloat v then
      v
    else if builtins.isString v then
      let
        s = builtins.tryEval (builtins.unsafeDiscardStringContext v);
      in
      if !s.success || lib.hasInfix storePrefix s.value then null else s.value
    else
      null;

  sanitize =
    depth: raw:
    let
      attempt = builtins.tryEval raw;
      v = attempt.value;
    in
    if !attempt.success || v == null then
      null
    else if builtins.isBool v || builtins.isInt v || builtins.isFloat v || builtins.isString v then
      sanitizePrim v
    else if builtins.isFunction v || builtins.isPath v then
      null
    else if builtins.isList v then
      if v == [ ] then
        null
      else
        let
          items = map sanitizePrim v;
        in
        if builtins.all (x: x != null) items then items else null
    else if builtins.isAttrs v then
      if depth <= 0 then
        null
      else
        let
          isDrv = builtins.tryEval (lib.isDerivation v);
        in
        if !isDrv.success || isDrv.value then
          null
        else
          let
            names = builtins.tryEval (builtins.attrNames v);
          in
          if !names.success || names.value == [ ] then
            null
          else
            let
              entries = builtins.foldl' (
                acc: k:
                let
                  child = builtins.tryEval (sanitize (depth - 1) v.${k});
                in
                if child.success && child.value != null then acc // { ${k} = child.value; } else acc
              ) { } names.value;
            in
            if entries == { } then null else entries
    else
      null;

  resolveConcrete =
    segs:
    let
      found = builtins.tryEval (lib.attrByPath segs null eval.config);
    in
    if found.success then sanitize maxDepth found.value else null;

  resolveWildcard =
    opts: segs:
    if segs == [ ] then
      let
        hasDef = builtins.tryEval (builtins.isAttrs opts && builtins.hasAttr "default" opts);
      in
      if hasDef.success && hasDef.value then sanitize maxDepth opts.default else null
    else
      let
        head = builtins.head segs;
        tail = builtins.tail segs;
      in
      if head == "<name>" then
        let
          sub = builtins.tryEval (opts.type.getSubOptions [ ]);
        in
        if sub.success then resolveWildcard sub.value tail else null
      else
        let
          hasNext = builtins.tryEval (builtins.isAttrs opts && builtins.hasAttr head opts);
        in
        if hasNext.success && hasNext.value then resolveWildcard opts.${head} tail else null;

  collectEntries =
    resolver: paths:
    builtins.foldl' (
      acc: segs:
      let
        val = resolver segs;
        key = builtins.concatStringsSep "." segs;
      in
      if val != null then acc // { ${key} = val; } else acc
    ) { } paths;

  concreteResults = collectEntries resolveConcrete spec.concrete;
  wildcardResults = collectEntries (resolveWildcard eval.options) spec.wildcard;
in
concreteResults // wildcardResults
