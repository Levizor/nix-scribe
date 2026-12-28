---
name: nix-module-scanner
description: Guide and patterns for implementing nix-scribe NixModule contracts and single-stage filesystem Scanners using nix-scribe-gen, nix-scribe-probe, and upstream documentation verification.
---

# NixModule & Scanner Architecture Guide

Every `nix-scribe` component pairs a declarative `NixModule` contract in `src/nix_scribe/modules/nixos/` with a single-stage pure-filesystem `Scanner` in `src/nix_scribe/scanners/`.

## Ground-Truth Verification First

Never guess config paths, systemd unit names, default values, or option semantics from memory *(run these directly inside the project devShell; prefix with `direnv exec .` only if outside a loaded devShell)*:

1. **Inspect NixOS options & upstream declarations**:
   ```bash
   nix-scribe-gen <prefix> --inspect
   ```
   Read the upstream NixOS module file listed under `Declarations` (at `$NIX_SCRIBE_NIXPKGS_PATH/<declaration>`) to see how NixOS generates config files, defaults, assertions, and systemd units.
2. **Inspect real distro packages** *(for package-backed modules)*:
   ```bash
   nix-scribe-probe <nixpkgs-pkg>
   ```
   Check `/etc/**` paths, drop-in `.d/` dirs, systemd unit names + `Alias=` lines, binaries, bounded config previews, and `postinst`/`ucf`/`%ghost` hints across Ubuntu, Fedora, and Arch (with `--override <distro>=<pkg>` and `--release <distro>=<rel>` when needed).
3. **Verify semantics with web search / official docs**:
   Whenever config syntax, default values, distro differences, or system-level behavior (especially for non-package system modules like `time`, `i18n`, `console`, `networking.firewall`, `systemd`) are not 100% clear from local inspection, proactively use web search to check official upstream docs, man pages, Arch Wiki, or NixOS documentation before writing code.
4. **Do not probe the developer's live host or run ad-hoc `python -c` one-liners**:
   The developer's host is typically NixOS, not a target Ubuntu/Fedora/Arch machine. Never inspect host `/etc/**` or run throwaway `python -c` validation scripts; rely on `nix-scribe-gen`, `nix-scribe-probe`, upstream docs, and repeatable `pytest` tests.

## Declarative `NixModule` Contract

Scaffold from `options.json` first, then prune to only the options the scanner actually maps:

```bash
nix-scribe-gen <prefix> -o src/nix_scribe/modules/nixos/<category>/<name>.py
```

```python
from typing import Any

from nix_scribe.lib.nix_module import NixModule, option


class MyService(
    NixModule,
    prefix="services.myService",
    claims={"my-service"},
):
    """My Service NixOS configuration."""

    enable: bool = option(nix_default=False)
    port: int = option(nix_default=8080)
    settings: dict[str, Any] = option()
    extraPackage: Any = option(arguments={"pkgs"})
```

### Contract Rules
- **Slim, scanner-scoped contracts (current convention)**: Only keep options that the scanner actually populates (plus `enable`), pruning dead/unpopulated scaffolded fields and NixOS-only plumbing (`package`, `user`, `group` unless scanned). This keeps contracts clean and avoids `pytest -m meta` breakage when upstream nixpkgs removes unused options. Never use "slim contracts" as an excuse to skip straightforward, filesystem-detectable options (plugins, OEM drivers, WSI layers, structured config keys) — map those options first, then trim the remaining unused fields.
- **Natural Python types only**: Use `bool`, `int`, `str`, `list[str]`, `dict[str, Any]`. Never use `| None` in option annotations — all options are presence-driven and default implicitly until set.
- **Contract `nix_default` metadata**: Declare static upstream NixOS defaults directly on options via `option(..., nix_default=...)` (or a nested dict for freeform `settings` options, e.g. `nix_default={"KillUserProcesses": False}`). `nix-scribe-gen` scaffolds static defaults automatically from `options.json`, `pytest -m meta` cross-checks them against nixpkgs, and `--defaults keep-enable|strip|comment|keep` filters matching defaults post-scan. Never populate Python attributes from `nix_default`. Skip dynamic `<name>` submodule options, `defaultText`, and expression defaults (e.g. `config.security.pam.u2f.enable`) — `pytest -m meta` skips non-literal defaults silently, so confirm the default in `options.json` / `--inspect` is a literal.
- **Package & resource claims**: Declare claimed nixpkgs package names via `claims={"<pkg>"}` (`str` sugar for `PackageClaim("<pkg>")`), typed `Claim` subclasses such as `PortClaim` (`modules/nixos/networking/firewall.py`) or `SysctlClaim` (`modules/nixos/boot/sysctl.py`), conditionally on an option (`option(..., claims={...})`), or dynamically via `mod.claim(...)`. Only claim ports/sysctls that NixOS opens/manages by default when the module's emitted config is active (e.g. `openFirewall` defaulting to `true`/`cfg.enable`). Determine exact claim names from multiple sources (never guess or rely on a single heuristic):
  1. **Upstream NixOS module source (primary)**: Check `<prefix>.package`, `openFirewall`, and sysctl definitions in `nix-scribe-gen <prefix> --inspect` and `$NIX_SCRIBE_NIXPKGS_PATH/<declaration>` to see which nixpkgs package(s), ports, or sysctl keys the NixOS module manages by default.
  2. **`pkgmap` CLI (cross-check against host resolution)**: Run `pkgmap resolve <distro-pkg> --from <ubuntu|fedora|arch> --to nixpkgs --fallback` (available on `PATH` in the devShell) to check what nixpkgs name `nix-scribe`'s package resolver emits for the host package(s). Treat `pkgmap` as a supplementary hint — it can occasionally miss or mis-map split packages.
  3. **Nixpkgs search / web search**: When ambiguous, check `nix search nixpkgs <term>` or official nixpkgs/NixOS docs.
  4. **Empirical validation**: Run `NIX_SCRIBE_META_MODULES=<contract.py> pytest -m meta -v` to confirm every `str`/`PackageClaim` exists in upstream nixpkgs `packages.json` (non-package `Claim` subclasses are ignored by the metatest).
  - **Interpreter package-set claims**: Prefer unversioned nixpkgs aliases (`python3Packages.<pkg>`, `perlPackages.<pkg>`, `phpExtensions.<pkg>`, `rubyPackages.<pkg>`) instead of versioned sets (`python313Packages.*`, `python314Packages.*`) so claims stay valid across stable/unstable interpreter transitions. Keep standalone versioned packages (`python314`, `openjdk21`, `postgresql_16`, `qt5.*`/`qt6.*`) and incompatible Lua sets (`lua51Packages.*` vs `lua54Packages.*`) versioned. Note that `packages.json` / `search.nixos.org` omits `python3Packages.*` because nixpkgs defines it with `dontRecurseIntoAttrs`; `pytest -m meta` resolves unversioned aliases against `packages.json` and rejects versioned interpreter package-set claims.
- **Module arguments**: Declare `arguments={"pkgs"}` (or `{"lib"}`, `{"config"}`) on any option that emits a `nix_raw(...)` / `nix_call(...)` / `nix_with_expr(...)` referencing those NixOS module arguments.
- **Package lists use `nix_with_expr`**: Whenever emitting a list of Nix packages (e.g. `plugins`, `extraPackages`, `shells`, `systemPackages`), annotate the option as `Any = option(arguments={"pkgs"})` (not `list[Any]`, so unset defaults to `None` instead of `[]`) and emit `nix_with_expr("pkgs", [nix_raw(pkg) for pkg in ...])` — or a narrower scope like `nix_with_expr("pkgs.obs-studio-plugins", ...)` / `nix_with_expr("pkgs.tmuxPlugins", ...)` when all items come from one package set — rather than repeating `pkgs.` inside `[nix_raw("pkgs.foo"), ...]`.
- **Companion assets**: Emit raw files via `Asset("filename", content)` (or `nix_call("builtins.readFile", Asset(...))`). Do not hand-write relative file paths.

## Single-Stage `Scanner`

Place scanners in `src/nix_scribe/scanners/<category>/<name>.py`:
- **Top-level prefixes** (e.g. `time`, `i18n`, `console`, `fonts`, `zramSwap`) use a matching category directory and filename: `src/nix_scribe/modules/nixos/<name>/<name>.py` and `src/nix_scribe/scanners/<name>/<name>.py` (with `Scanner("<name>")`).
- **Package `__init__.py` required**: Any new directory under `src/nix_scribe/scanners/` must include an empty `__init__.py` so `ScannerLoader` (`pkgutil.walk_packages`) discovers the scanner.

```python
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.kv import parse_kv
from nix_scribe.lib.config_reader import ConfigReader
from nix_scribe.lib.parsers.scalars import parse_int
from nix_scribe.lib.scanner import Scanner, ScannerPhase
from nix_scribe.modules.nixos.services.my_service import MyService

my_service = Scanner("services.my_service", phase=ScannerPhase.NORMAL)

CONFIG_PATHS = ["/etc/my_service/config.conf", "/etc/my_service/conf.d"]
UNIT_NAMES = ["my-service.service", "myserviced.service"]


@my_service.scanner()
def scan(context: SystemContext) -> MyService | None:
    enabled = any(context.systemctl.is_enabled(u) for u in UNIT_NAMES)
    has_config = any(context.path_exists(p) for p in CONFIG_PATHS)
    if not enabled and not has_config:
        return None

    reader = ConfigReader(context, parse_kv)
    config = reader.read_merge_configs_from_paths_list(CONFIG_PATHS)

    mod = MyService(enable=True)
    port = parse_int(config.get("port"))
    if port is not None:
        mod.port = port
    return mod
```

*(Only add `import logging` and `logger = logging.getLogger(__name__)` when actually logging a warning — `ruff` does not flag unused module-level `logger` assignments.)*

### Scanner Rules
- **100% pure filesystem**: Inspect target state strictly through `SystemContext` (`path_exists`, `is_dir`, `is_file`, `is_masked`, `is_setuid`, `has_separate_lib64`, `stat`, `read_file`, `read_file_bytes`, `list_directory`, `list_files`, `find_executable_path`, `systemctl.exists`, `systemctl.is_enabled`, `systemctl.read_unit`). Never execute host binaries (`systemctl`, `mount`, `stat`), never call `context.resolve_path()` or `import os` for directory walks (use `posixpath` + `context.list_files(dir, suffix=...)`), and never hand-roll systemd unit/drop-in loaders (use `context.systemctl.read_unit()`). `systemctl.is_enabled()` already handles masked units, so do not add a redundant `is_masked()` guard before it.
- **Presence-only scanners**: When a scanner only checks markers (binaries, systemd system/user units, files, dirs, masks, or conflicting units) and returns `Contract(enable=True)`, use `presence_scanner(...)` from `nix_scribe.lib.scanner` instead of writing boilerplate `scan()`:
  ```python
  from nix_scribe.lib.scanner import presence_scanner
  from nix_scribe.modules.nixos.services.my_service import MyService

  my_service = presence_scanner(
      "services.my_service",
      MyService,
      binaries=("my-service",),
      units=("my-service.service",),
      unit_mode="exists",  # or "enabled" (default)
      mask_units=("my-service.service",),
      conflict_units=("other.service",),
  )
  ```
- **Path constants at module top**: Define all scanned paths and unit names as top-level constants.
- **Reuse parsers and `ConfigReader`**:
  - Use `ConfigReader.read_merge_configs_from_paths_list` for ordered paths, `ConfigReader.read_shadowed_configs` for systemd-style shadowed base files + drop-in directories, and `collect_shadowed_files` when you need the resolved drop-in paths directly.
  - `ConfigReader` defaults to `normalize=False`. Keep that default for typed or string options (hex colors, numeric IDs, versions), and pass `normalize=True` only when feeding freeform INI/KV dicts straight into NixOS `settings`.
  - `ConfigReader` handles both I/O and parse errors internally, so scanners must never `import configparser` or catch parse/I/O errors around config reads.
  - Existing general parsers include `parse_kv` (`KEY=VALUE`), `parse_space_kv` (`KEY VALUE`), `parse_ini` (INI), `parse_pam` (PAM), `parse_sudoers` (Sudoers), and `scalars` (`parse_int`, `parse_number`, `parse_bool`). Always reuse `scalars.parse_bool`/`parse_int`/`parse_number` instead of writing per-scanner equivalents or chaining `parse_int` before `parse_number`.
  - Reusable new parsers belong in `src/nix_scribe/lib/parsers/<name>.py` with unit tests in `tests/lib/test_<name>_parser.py`.
- **Use `configured_fields()` instead of flag variables**: When building an optional sub-module (e.g. `style = LimineStyle()`), check `if style.configured_fields():` instead of tracking parallel `has_*` / `populated` booleans.
- **Format-pure parsers**: Parsers must represent the file format's own schema (e.g. `"LOCAL"` / `"UTC"`, structured dicts, dataclasses) and must never encode NixOS option semantics or scanner-specific booleans (e.g. don't return `True`/`False` for `"LOCAL"`/`"UTC"` in `parse_adjtime`). Translate parsed values to NixOS options inside the scanner.
- **Concise Scanners & Parser Separation**:
  - Always check `src/nix_scribe/lib/` and `src/nix_scribe/lib/parsers/` before writing new helpers.
  - Keep all string, token, flag, bool, and format parsing in `src/nix_scribe/lib/parsers/` — scanners should only read via `ConfigReader`/`SystemContext` and map parsed data to `NixModule` fields.
  - Aim to keep scanner files short and readable (under ~150 lines where practical); skip low-value exotic options and fragile raw-config text splicing.
- **Type-based dependency injection**: Declare only the parameters a scanner needs — 0-arg `scan()` (e.g. `virtualisation.vmVariant`), `context: SystemContext`, `claims: ClaimRegistry | None = None`, or `state: ScanState | None = None` in any order. Default optional `claims`/`state` parameters to `None` so standalone unit tests can call `scanner.scan(context)` directly.
- **Cross-scanner state (`ScanState`)**: `LATE` scanners can inspect earlier module outputs via type-indexed lookups: `state.get(ModuleType)`, `state.of_type(ModuleType)`, and `state.has(ModuleType)`. Recorded modules are deeply frozen (`NixModule.freeze()`), so scanners only control their own emitted output (single-writer ownership).
- **Execution phases**: Use `ScannerPhase.EARLY` (10), `ScannerPhase.NORMAL` (50, default), or `ScannerPhase.LATE` (100, consumers such as `environment.system_packages`, `networking.firewall`, and `boot.sysctl`).
- **Domain *why* comments (no *what* comments)**: Give every non-trivial scanner a 3–6 line module docstring covering its distro sources (Ubuntu/Fedora/Arch differences) and key NixOS caveats/omissions. Never restate Python syntax or use numbered comments; add crisp 1–2 line inline *why* comments only for non-obvious distro quirks, NixOS assertions/type constraints, or cross-scanner ownership boundaries.
- **Default-values policy**:
  1. Always assign the actual observed value on the `NixModule` unconditionally (e.g. `mod.autoStart = enabled`, `mod.histSize = hist_size`). Never write manual default-avoidance guards in scanners (e.g. `if not enabled: mod.autoStart = False` or `if hist_size != 2000:`), because an upstream NixOS default flip will silently break the scanner. Declare static upstream NixOS defaults on the contract via `option(..., nix_default=...)` and rely on the post-scan `--defaults keep-enable|strip|comment|keep` filter instead.
  2. Emit top-level `enable = false` only when NixOS defaults `enable = true` and the source system explicitly disabled or masked it.
  3. Do not try to deduplicate indirect NixOS `mkDefault` chains across unrelated scanners.
