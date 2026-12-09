---
name: nixos-options
description: Inspect authoritative NixOS options, declarations, and upstream nixpkgs module source using nix-scribe-gen, $NIX_SCRIBE_NIXPKGS_PATH, and nix eval.
---

# Discovering & Inspecting NixOS Options

When mapping system settings to NixOS options, always verify exact option names, types, defaults, and upstream module behavior rather than guessing from memory.

## 1. Inspect Options & Declarations with `nix-scribe-gen` (Preferred)

`nix-scribe-gen` reads cached NixOS `options.json` (no slow Nix evaluation needed):

```bash
# Inspect option types, defaults, examples, descriptions, and upstream declarations
direnv exec . nix-scribe-gen <prefix> --inspect

# Machine-readable JSON output
direnv exec . nix-scribe-gen <prefix> --inspect --json

# Scaffold a declarative NixModule contract directly from options.json
direnv exec . nix-scribe-gen <prefix> -o src/nix_scribe/modules/nixos/<category>/<name>.py
```

### Read Upstream NixOS Module Source

`nix-scribe-gen --inspect` prints the upstream `Declarations` paths (e.g. `nixos/modules/services/networking/ntp/chrony.nix`). Inside the devShell, `$NIX_SCRIBE_NIXPKGS_PATH` points directly to the repo's pinned `nixpkgs` store path, so you can read the actual NixOS module implementation:

```bash
cat "$NIX_SCRIBE_NIXPKGS_PATH/nixos/modules/services/networking/ntp/chrony.nix"
```

Reading the declaration file shows how NixOS renders upstream config files, applies defaults, and enforces `assertions`.

## 2. Verify with Web Search / NixOS Manual When Needed

If an option's semantics, runtime defaults, or upstream config interaction are unclear, proactively use web search to check the NixOS manual, NixOS Wiki, or upstream project documentation.

## 3. Fallback: Query Local `nixpkgs` Directly via `nix eval`

Use `nix eval` when inspecting dynamic submodule types or options not expanded in `options.json`.

### List Sub-Attributes of an Option Path
```bash
nix eval --json --impure --expr '
  let
    eval = import <nixpkgs/nixos/lib/eval-config.nix> { modules = []; };
  in builtins.attrNames eval.options.<attribute.path>
'
```

### List Sub-Options of Dynamic Sets (e.g. `services.<name>`, `luks.devices.<name>`)
```bash
nix eval --json --impure --expr '
  let
    eval = import <nixpkgs/nixos/lib/eval-config.nix> { modules = []; };
  in builtins.attrNames (eval.options.<attribute.path>.type.getSubOptions [])
'
```

### Inspect Full Metadata (Type, Default, Description) for an Option
```bash
nix eval --json --impure --expr '
  let
    eval = import <nixpkgs/nixos/lib/eval-config.nix> { modules = []; };
    opt = eval.options.<attribute.path>.<option_name>;
  in {
    type = opt.type.name;
    description = opt.description or null;
    default = opt.default or null;
  }
'
```
