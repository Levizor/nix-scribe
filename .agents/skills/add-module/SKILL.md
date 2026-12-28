---
name: add-module
description: End-to-end checklist for implementing and verifying a single NixOS module contract and scanner in nix-scribe from a target option prefix or GitHub issue.
---

# Add Module Workflow

Use this checklist when asked to implement a single `nix-scribe` module/scanner from a target NixOS option prefix (e.g. `services.chrony`, `time.timeZone`, `hardware.bluetooth`) or a `[Module]:` GitHub issue.

*(Run commands directly inside the loaded project devShell; prefix with `direnv exec .` only if outside it.)*

## Required Companion Skills

Read these reference skills for code templates, detailed rules, and examples rather than guessing:
- **Option & declaration lookup**: [nixos-options](../nixos-options/SKILL.md)
- **Contract, `claims`, `Asset`, and scanner patterns**: [nix-module-scanner](../nix-module-scanner/SKILL.md)
- **Unit (`tmp_path`), `meta`, and `nix_eval` test templates**: [module-testing](../module-testing/SKILL.md)

## Step 1: Research Ground Truth (Never Guess)

1. Follow [nixos-options](../nixos-options/SKILL.md): run `nix-scribe-gen <prefix> --inspect` and read the upstream NixOS declaration at `$NIX_SCRIBE_NIXPKGS_PATH/<declaration>` to verify exact option types, defaults, assertions, generated config behavior, and any default firewall ports (`openFirewall`) or sysctl keys.
2. For package-backed modules, inspect cross-distro layouts:
   ```bash
   nix-scribe-probe <nixpkgs-pkg>
   ```
   Check `/etc/**` files and drop-in `.d/` dirs, systemd unit names + `Alias=` lines, binaries, default config previews, and `postinst`/`ucf`/`%ghost` hints (using `--override <distro>=<pkg>` and `--release <distro>=<rel>` when needed).
3. Proactively use web search to check official upstream docs (man pages, Arch Wiki, Debian/Ubuntu/Fedora docs, NixOS manual) whenever config syntax, defaults, distro differences, or system-level behavior (e.g. `time`, `i18n`, `console`, `networking.firewall`) are not 100% clear from local tools alone.

## Step 2: Implement Contract and Scanner

Follow [nix-module-scanner](../nix-module-scanner/SKILL.md) for templates and rules:
1. Scaffold the contract from `options.json`:
   ```bash
   nix-scribe-gen <prefix> -o src/nix_scribe/modules/nixos/<category>/<name>.py
   ```
2. Map all straightforward, filesystem-detectable options (plugins, OEM drivers, WSI layers, structured config keys) before trimming dead, unpopulated scaffolded fields (slim-contract convention). Never use "slim contracts" as an excuse to skip detectable options. Keep/add verified static `nix_default=...` values (confirm literals in `--inspect` — `pytest -m meta` skips non-literal expression defaults), add verified `claims={...}` (packages plus typed `PortClaim` / `SysctlClaim` for resources NixOS manages by default when active), declare `arguments={...}` on any raw Nix expressions, and emit package lists (`plugins`, `extraPackages`, `shells`, etc.) using `nix_with_expr("pkgs", ...)` (or a narrower scope like `"pkgs.obs-studio-plugins"`) with `Any = option(arguments={"pkgs"})` (not `list[Any]`) instead of repeating `pkgs.` on each item.
3. Check `src/nix_scribe/lib/` and `src/nix_scribe/lib/parsers/` (including `scalars.parse_bool`/`parse_int`/`parse_number`) before writing new helpers. Keep all string, token, flag, bool, and format parsing in format-pure, scanner-agnostic parsers under `src/nix_scribe/lib/parsers/<name>.py` (+ `tests/lib/test_<name>_parser.py`), returning format-native values rather than NixOS-mapped booleans.
4. Implement the pure-filesystem `Scanner` in `src/nix_scribe/scanners/<category>/<name>.py` (creating `src/nix_scribe/scanners/<category>/__init__.py` for any new category). For presence-only scanners that only return `Contract(enable=True)`, use `presence_scanner(...)` from `nix_scribe.lib.scanner` (supports `binaries`, `units`, `unit_mode`, `user_units`, `files`, `dirs`, `conflict_units`, `mask_units`, `mask_user_units`). Otherwise use `SystemContext` (`list_files`, `has_separate_lib64`, `systemctl.read_unit`, etc. — never `resolve_path()`, `import os` directory loops, or redundant `is_masked()` before `is_enabled()`) and `ConfigReader` (`read_merge_configs_from_paths_list`, `read_shadowed_configs` / `collect_shadowed_files`; defaults to `normalize=False`, opt into `normalize=True` only for freeform INI/KV `settings`), returning `None` when unconfigured. Request only the dependencies needed via type-based DI (`scan()`, `context: SystemContext`, and for `ScannerPhase.LATE` consumers `claims: ClaimRegistry | None = None` or `state: ScanState | None = None`). Let `ConfigReader` handle I/O and parse errors internally (never `import configparser` or catch parse/I/O errors in scanners), omit `logger` unless actually logging, and use `submod.configured_fields()` instead of parallel `has_*` / `populated` flags. Keep scanners concise (under ~150 lines where practical; skip low-value exotic options and fragile raw-config text splicing) and follow the 3-rule default-values policy:
   - Always assign the actual observed value unconditionally (e.g. `mod.autoStart = enabled`, `mod.histSize = hist_size`). Never write manual default-avoidance guards in scanners (`if not enabled: mod.autoStart = False`, `if hist_size != 2000:`); rely on contract `nix_default=...` declarations and `--defaults keep-enable|strip|comment|keep` instead.
   - Emit top-level `enable = false` only when NixOS defaults `enable = true` and the source system explicitly disabled or masked it.
   - Do not try to deduplicate indirect NixOS `mkDefault` chains across unrelated scanners.

## Step 3: Write Unit and NixOS Evaluation Tests

Follow [module-testing](../module-testing/SKILL.md) for templates and rules:
1. Add `tmp_path`-backed unit tests in `tests/scanners/test_<name>.py` (empty root -> `None`, realistic fixtures based on `nix-scribe-probe` / upstream docs, edge cases, `resolve_claims()`, `emit_config()`). Build real files, binaries, and systemd unit symlinks in `tmp_path` instead of mocking `SystemContext`.
2. Add a `@pytest.mark.nix_eval` test using `assert_nix_evaluates` to verify the scanner's rendered output evaluates cleanly against real NixOS `eval-config.nix`.

## Step 4: Run All Verification Gates

Every gate must pass with clean empirical output before finishing *(also glance for unused module-level `logger` assignments and dead `try/except` wrappers around `ConfigReader`, which `ruff` will not flag)*:

```bash
ruff check --fix
ruff format
ruff check
ruff format --check
pytest
NIX_SCRIBE_META_MODULES=src/nix_scribe/modules/nixos/<category>/<name>.py pytest -m meta -v
pytest tests/scanners/test_<name>.py -m nix_eval -v
```

If testing against a local extracted root under `./test-root/`, also run:
```bash
nix-scribe ./test-root/<distro> -o /tmp/eval-check --confirm
nix-scribe-eval /tmp/eval-check
```

## Step 5: PR Description & Handoff Summary

Keep PR descriptions short and scannable in ~15 seconds. For module PRs, use this template:

````markdown
Add `<prefix>` module contract and scanner (claims: `<pkg>`). Part of #<issue> / Closes #<issue>

### Mapped Options
| Option | Source | Notes |
| --- | --- | --- |
| `<option>` | `<path or unit>` | `<concise mapping note>` |

### Decisions & Caveats
- <only non-obvious trade-offs, omitted options, or guarded NixOS assertions; max 3 bullets; omit section if none>

### Example Output
```nix
{
  <prefix> = {
    enable = true;
    # 5-10 lines of representative generated Nix
  };
}
```

**Checks:** ruff ✓ | pytest (N passed) ✓ | meta ✓ | nix_eval (N passed) ✓
````

Never include:
- File-by-file change lists (already in GitHub's *Files changed* tab)
- Test function name lists
- Pasted CLI, `pytest`, or `ruff` stdout
- Filler or intro paragraphs

For non-PR handoff summaries, report concisely:
- Contract path, scanner path, and mapped NixOS options
- Distro paths/units verified (from `nix-scribe-probe`, nixpkgs source, and/or upstream docs)
- Exact verification results for `ruff`, `pytest`, `pytest -m meta`, and `pytest -m nix_eval`
- Any deliberate omissions or NixOS edge cases found during research
