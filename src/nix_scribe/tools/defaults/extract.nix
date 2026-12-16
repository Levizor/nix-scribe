# Extracts JSON-safe NixOS option defaults directly from eval.options in eval-config.nix.
#
# Uses nix-instantiate against eval-config.nix instead of options.json because:
# - options.json stores default values as raw Nix expression text rather than
#   typed JSON values, requiring fragile Nix expression parsing.
# - Inspecting eval.options directly extracts declared defaults as native typed
#   values, including static submodule sub-options (e.g. logind.nix's
#   `settings.Login.KillUserProcesses = false`), while skipping `defaultText`
#   expressions, `eval.config` cross-module injections, `apply` transforms, and
#   dynamic `<name>` / `*` submodules.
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

  isStaticSubmoduleType =
    t:
    let
      name = t.name or null;
    in
    if name == "submodule" then
      true
    else if name == "coercedTo" && t ? nestedTypes && t.nestedTypes ? finalType then
      isStaticSubmoduleType t.nestedTypes.finalType
    else if name == "uniq" && t ? nestedTypes && t.nestedTypes ? elemType then
      isStaticSubmoduleType t.nestedTypes.elemType
    else
      false;

  isStaticSubmodule =
    opt:
    let
      check = builtins.tryEval (opt ? type && opt.type ? getSubOptions && isStaticSubmoduleType opt.type);
    in
    check.success && check.value;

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
    else if builtins.isPath v then
      null
    else if builtins.isList v then
      if v == [ ] then
        null
      else
        let
          items = map sanitizePrim v;
        in
        if builtins.all (x: x != null) items then items else null
    else
      let
        isFn = builtins.tryEval (lib.isFunction v);
      in
      if !isFn.success || isFn.value then
        null
      else if builtins.isAttrs v then
        if depth <= 0 then
          null
        else
          let
            isSpecial = builtins.tryEval (lib.isDerivation v || v ? _type);
          in
          if !isSpecial.success || isSpecial.value then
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
                  if lib.hasInfix storePrefix k then
                    acc
                  else
                    let
                      child = builtins.tryEval (sanitize (depth - 1) v.${k});
                    in
                    if child.success && child.value != null then acc // { ${k} = child.value; } else acc
                ) { } names.value;
              in
              if entries == { } then null else entries
      else
        null;

  flattenSanitized =
    segs: v:
    if builtins.isAttrs v then
      lib.concatMap (k: flattenSanitized (segs ++ [ k ]) v.${k}) (builtins.attrNames v)
    else
      [
        {
          inherit segs;
          value = v;
        }
      ];

  lookupOption =
    node: segs:
    let
      nodeEval = builtins.tryEval node;
    in
    if !nodeEval.success || !builtins.isAttrs nodeEval.value then
      null
    else if segs == [ ] then
      nodeEval.value
    else
      let
        cur = nodeEval.value;
        head = builtins.head segs;
        tail = builtins.tail segs;
        isOpt = builtins.tryEval (lib.isOption cur);
      in
      if isOpt.success && isOpt.value then
        if isStaticSubmodule cur then
          let
            sub = builtins.tryEval (cur.type.getSubOptions [ ]);
          in
          if sub.success && builtins.isAttrs sub.value && builtins.hasAttr head sub.value then
            lookupOption sub.value.${head} tail
          else
            null
        else
          null
      else if builtins.hasAttr head cur then
        lookupOption cur.${head} tail
      else
        null;

  collectOptionTree =
    depth: segs: node:
    if depth <= 0 then
      [ ]
    else
      let
        nodeEval = builtins.tryEval node;
      in
      if !nodeEval.success || !builtins.isAttrs nodeEval.value then
        [ ]
      else
        let
          cur = nodeEval.value;
          isOpt = builtins.tryEval (lib.isOption cur);
        in
        if isOpt.success && isOpt.value then
          extractOption depth segs cur
        else
          let
            names = builtins.tryEval (builtins.attrNames cur);
          in
          if !names.success then
            [ ]
          else
            lib.concatMap (
              k:
              if k == "_module" || k == "_freeformOptions" || lib.hasInfix storePrefix k then
                [ ]
              else
                collectOptionTree (depth - 1) (segs ++ [ k ]) cur.${k}
            ) names.value;

  extractOption =
    depth: segs: opt:
    let
      subEntries =
        if depth > 0 && isStaticSubmodule opt then
          let
            sub = builtins.tryEval (opt.type.getSubOptions [ ]);
          in
          if sub.success && builtins.isAttrs sub.value then
            let
              names = builtins.tryEval (builtins.attrNames sub.value);
            in
            if names.success then
              lib.concatMap (
                k:
                if k == "_module" || k == "_freeformOptions" || lib.hasInfix storePrefix k then
                  [ ]
                else
                  collectOptionTree (depth - 1) (segs ++ [ k ]) sub.value.${k}
              ) names.value
            else
              [ ]
          else
            [ ]
        else
          [ ];

      hasPlainDefault = builtins.tryEval (opt ? default && !(opt ? defaultText));
      directEntries =
        if hasPlainDefault.success && hasPlainDefault.value then
          let
            val = sanitize maxDepth opt.default;
          in
          if val != null then flattenSanitized segs val else [ ]
        else
          [ ];
    in
    subEntries ++ directEntries;

  extractPath =
    segs:
    let
      target = lookupOption eval.options segs;
    in
    if target == null then
      [ ]
    else
      let
        isOpt = builtins.tryEval (lib.isOption target);
      in
      if isOpt.success && isOpt.value then extractOption maxDepth segs target else [ ];
in
lib.concatMap extractPath spec.paths
