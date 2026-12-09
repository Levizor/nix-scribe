---
name: add-module
description: End-to-end checklist for implementing and verifying a single NixOS module contract and scanner in nix-scribe from a target option prefix or GitHub issue.
---

# Add Module Workflow

Use this checklist whenever asked to implement a single `nix-scribe` module/scanner from a target NixOS option prefix (e.g. `services.chrony`, `time.timeZone`, `hardware.bluetooth`) or a `[Module]:` GitHub issue.

## Step 1: Research Ground Truth (Never Guess)

1. **Inspect NixOS options and upstream declarations**:
   ```bash
   direnv exec . nix-scribe-gen <prefix> --inspect
   ```
   Open and read the upstream nixpkgs module file listed in `Declarations` (at `$NIX_SCRIBE_NIXPKGS_PATH/<declaration>`) to verify exact option types, defaults, assertions, and generated config behavior.
2. **Inspect cross-distro package layouts** *(for package-backed modules)*:
   ```bash
   direnv exec . nix-scribe-probe <nixpkgs-pkg>
   ```
   Check `/etc/**` config files and drop-in `.d/` dirs, systemd unit names and `Alias=` entries, binaries, bounded default config previews, and `postinst`/`ucf`/`%ghost` hints. Use `--ubuntu`, `--fedora`, `--arch`, or `--aur` if a package is split across subpackages (e.g. `openssh` -> `openssh-server`).
3. **Verify upstream docs via web search**:
   Proactively search official documentation (man pages, Arch Wiki, Debian/Ubuntu/Fedora docs, upstream project docs, NixOS manual) to confirm:
   - exact config file syntax, quoting, precedence, and drop-in merge rules
   - default values vs explicitly configured values
   - distro-specific paths and unit names (especially for system-level modules without a single package, such as `time`, `i18n`, `console`, `networking.firewall`)
   - NixOS assertions or cross-module requirements (e.g. `programs.zsh.enable` when setting a user's shell)

## Step 2: Scaffold and Prune the `NixModule` Contract

1. Scaffold the contract from `options.json`:
   ```bash
   direnv exec . nix-scribe-gen <prefix> -o src/nix_scribe/modules/nixos/<category>/<name>.py
   ```
2. Prune the generated class down to only the options the scanner will populate.
3. Add `claims={...}` for managed nixpkgs packages and `arguments={"pkgs"}` (etc.) on any option emitting raw Nix expressions.
4. Keep natural Python type hints only (never `| None`).

## Step 3: Implement Parser (if needed) and Scanner

1. If a non-trivial config format is needed, add a pure parser in `src/nix_scribe/lib/parsers/<name>.py` with unit tests in `tests/lib/test_<name>_parser.py`.
2. Implement the single-stage `Scanner` in `src/nix_scribe/scanners/<category>/<name>.py`:
   - Define file/directory paths and systemd unit names as top-level constants.
   - Read target files strictly via `SystemContext` and `ConfigReader`. Never invoke host binaries.
   - Return `None` cleanly when the service/feature is not present or configured on the target root.
   - Verify the scanner is discovered automatically by `ScannerLoader`.

## Step 4: Write Unit and NixOS Evaluation Tests

1. Add `tmp_path`-backed scanner unit tests in `tests/scanners/test_<name>.py`:
   - Empty root -> returns `None`.
   - Realistic config fixtures (based on `nix-scribe-probe` previews and upstream docs) -> asserts populated contract fields, `resolve_claims()`, and `emit_config()` output.
   - Edge cases (drop-in `.d/` precedence, comments, malformed lines, distro-specific paths/unit aliases).
2. Add a `@pytest.mark.nix_eval` test using the `assert_nix_evaluates` fixture from `tests/conftest.py` to verify the scanner's rendered output evaluates cleanly against real NixOS `eval-config.nix` (types, enums, assets, and assertions).

## Step 5: Run All Verification Gates

Every gate must pass with clean empirical output before finishing:

```bash
# Lint and formatting
direnv exec . ruff check --fix
direnv exec . ruff format
direnv exec . ruff check
direnv exec . ruff format --check

# Fast unit test suite
direnv exec . pytest

# Upstream nixpkgs contract metatest (validates option paths & package claims)
NIX_SCRIBE_META_MODULES=src/nix_scribe/modules/nixos/<category>/<name>.py direnv exec . pytest -m meta -v

# Real NixOS evaluation check (types, enums, assets, assertions)
direnv exec . pytest tests/scanners/test_<name>.py -m nix_eval -v
```

If testing against a local extracted root under `./test-root/`, also run:
```bash
direnv exec . nix-scribe ./test-root/<distro> -o /tmp/eval-check --confirm
direnv exec . nix-scribe-eval /tmp/eval-check
```

## Step 6: Handoff Summary

Report concisely:
- Contract path, scanner path, and mapped NixOS options
- Distro paths/units verified (from `nix-scribe-probe` and/or upstream docs)
- Exact verification results for `ruff`, `pytest`, `pytest -m meta`, and `pytest -m nix_eval`
- Any deliberate omissions or NixOS edge cases found during research
