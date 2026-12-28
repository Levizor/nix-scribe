# nix-scribe - Agent Instructions

This document defines the core patterns and standards for `nix-scribe`. Adhere to these strictly to ensure consistency and quality.

## Implementation Standards
- **Tone & Language**: Write dead simple, clear developer English. Never use marketing fluff, AI buzzwords, or overly verbose explanations.
- **Comments & Domain Context**:
    - **No *what* comments**: Never restate Python syntax (`# Loop through files`, `# Return None if empty`). **Never use numbers in comments** (e.g. avoid `# 1.`, `# 2.` section headers).
    - **Yes to *why* comments**: Every non-trivial scanner should have a short module docstring (3–6 lines) summarizing which distro files/units it reads (including Ubuntu/Fedora/Arch differences) plus key NixOS interactions or intentional omissions. Add crisp 1–2 line inline comments wherever a branch encodes a non-obvious domain fact:
        - Cross-distro quirks (e.g. Arch `/usr/lib64 -> lib` vs Fedora split `lib64`, Ubuntu alternatives paths)
        - NixOS module assertions, `mkDefault` interactions, or type quirks (e.g. `pkgs.formats.ini` rejecting empty lists, single-device assertions)
        - Cross-scanner ownership or intentional skips (e.g. `boot.sysctl` skipping `disable_ipv6` owned by `networking`)
- **Type Safety**: Use type hints for all function signatures and complex variables. Use modern lowercase types for collections (e.g., `list[str]`, `dict[str, Any]`, `tuple[int, ...]`) instead of importing from `typing` (e.g., `List`, `Dict`).
- **Module & Scanner Pattern**:
    - **Declarative Contract (`NixModule`)**: Defined in `src/nix_scribe/modules/nixos/<category>/<name>.py` by subclassing `NixModule(prefix="<option.prefix>", claims={"<pkg>"})` and declaring options via `option(..., nix_default=...)`. Static NixOS defaults declared via `nix_default=...` (including nested dicts for freeform `settings` fields) are scaffolded by `nix-scribe-gen`, validated against `options.json` by `pytest -m meta`, and consumed by the post-scan `--defaults keep-enable|strip|comment|keep` filter.
    - **Option Type Hints**: Declare options using their natural Python type (e.g. `enable: bool = option(nix_default=False)`, `port: int = option(nix_default=22)`, `servers: list[str] = option()`). **Never use `| None` in option annotations** — all options are presence-driven and default implicitly to `None` (for scalars) or empty collection factories (for lists, dicts, sets) until populated by a scanner; `nix_default` only attaches metadata and never populates Python attributes.
    - **Scanner (`Scanner`)**: Defined in `src/nix_scribe/scanners/<category>/<name>.py` by instantiating `Scanner("<category>.<name>", phase=ScannerPhase.NORMAL)` and decorating `scan(...) -> <Contract> | None` with `@<scanner>.scanner()`. Dependencies are injected by type annotation at registration time (`lib/di.py`): request only what the scanner needs — 0-arg `scan()`, `context: SystemContext`, `claims: ClaimRegistry | None = None`, or `state: ScanState | None = None` in any order (default optional `claims`/`state` to `None` for simple standalone tests). Performs pure filesystem-based scanning via `SystemContext` (`path_exists`, `is_dir`, `is_file`, `is_masked`, `is_setuid`, `has_separate_lib64`, `stat`, `read_file`, `read_file_bytes`, `list_directory`, `list_files`, `find_executable_path`). Scanners must not call `resolve_path()` or `.stat()` directly, and must **never** invoke host binaries (`mount`, `systemctl`, `stat`).
- **Package & Resource Claiming**: Modules managing tools, services, ports, or sysctl keys declare claims statically on their `NixModule` class (`claims={...}`), conditionally on individual options (`option(..., claims={...})`), or dynamically via `mod.claim(...)`. Plain `str` entries are sugar for `PackageClaim("<pkg>")`, alongside typed `Claim` subclasses such as `PortClaim` (`modules/nixos/networking/firewall.py`) and `SysctlClaim` (`modules/nixos/boot/sysctl.py`). Only claim ports/sysctls that NixOS opens/manages by default when the emitted config is active. `NixScribe` collects normalized claims via `scan_data.resolve_typed_claims()` into the per-run `ScanState.claims` (`ClaimRegistry`), keeping `SystemContext`/`PackageState` read-only and lazy.
- **Execution Phases & `ScanState`**: Use `ScannerPhase.EARLY` (10), `ScannerPhase.NORMAL` (50, default), or `ScannerPhase.LATE` (100). `LATE` consumers (`environment.system_packages`, `networking.firewall`, `boot.sysctl`) read `ClaimRegistry` and/or `ScanState`. `ScanState` exposes type-indexed, read-only results (`state.get(ModuleType)`, `state.of_type(ModuleType)`, `state.has(ModuleType)`); recorded `NixModule` instances are deeply frozen via `NixModule.freeze()` to preserve single-writer ownership.
- **Package Managers**: Distro package managers subclass `PackageManager` in `src/nix_scribe/lib/packages/managers/` and register with `register_package_manager`.
- **System Context Privileges**: `SystemContext._run_command` is private and reserved strictly for internal privileged file fallback (`sudo cat`, `sudo test`). Modules must never execute shell commands.
- **Path Constants**: Define directory and configuration file path lists as constants at the top of the module file (e.g., `MODULES_PATHS = ["/etc/modules", "/etc/modules-load.d"]`) rather than hardcoding path strings inside scanner functions.
- **ConfigReader Abstraction**: Use `ConfigReader` (`read_config`, `read_merge_configs_from_paths_list`, `read_shadowed_configs`) and `collect_shadowed_files` with dedicated parser functions instead of manually looping over config files or drop-in directories. `ConfigReader` handles both I/O and parse errors internally, so scanners must never `import configparser` or wrap reads in parse/I/O error handlers.
- **Parser Purity & Location**: Place reusable parse functions in `src/nix_scribe/lib/parsers/<name>.py` with accompanying unit tests in `tests/lib/test_<name>_parser.py`. Parsers must stay format-pure and scanner-agnostic: return structured data representing the file's own schema (strings, literals, dicts, dataclasses) rather than NixOS-specific option semantics or booleans. Keep NixOS option translation inside the scanner.
- **Concise Scanners & Parser Separation**:
    - Always check `src/nix_scribe/lib/` and `src/nix_scribe/lib/parsers/` before writing new helpers (including `lib/parsers/scalars.py` for `parse_int`, `parse_number`, and `parse_bool`).
    - Keep all string, token, flag, bool, and format parsing in `src/nix_scribe/lib/parsers/` — scanners should only read via `ConfigReader`/`SystemContext` and map parsed data to `NixModule` fields.
    - Aim to keep scanner files short and readable (under ~150 lines where practical) by delegating parsing to `lib/parsers/` — never skip straightforward, filesystem-detectable NixOS options (plugins, OEM drivers, WSI layers, structured config keys) just to keep a contract or scanner shorter; only omit NixOS-only plumbing or options with no reliable system-level source.
- **Deep Merging**: `ConfigReader` handles dictionary merging internally via `always_merger`. Modules must never import `deepmerge` or perform manual merges.
- **Directory Detection**: Use `os.path.isdir()` in `ConfigReader` to maintain compatibility with `unittest.mock` and ensure reliable directory detection in real systems.

## NixOS Options Discovery & Mapping
- **Ground-Truth Verification**: Never guess NixOS option names, config file paths, systemd unit names, or default semantics from memory *(run tools directly inside the loaded devShell; prefix with `direnv exec .` only if running outside it)*:
  - Inspect options and upstream nixpkgs declarations via `nix-scribe-gen <prefix> --inspect` (and read `$NIX_SCRIBE_NIXPKGS_PATH/<declaration>` when needed).
  - Inspect cross-distro `/etc/**` paths, default config previews, systemd units, and install-script hints via `nix-scribe-probe <pkg>`.
  - Proactively use web search / official upstream documentation (man pages, Arch Wiki, Debian/Ubuntu/Fedora docs, NixOS manual) to verify real-world config syntax, defaults, and distro differences.
  - Do not inspect the developer's live host `/etc` or run ad-hoc `python -c` shell one-liners to verify assumptions; validate via `nix-scribe-gen`, `nix-scribe-probe`, `nix-scribe-eval`, upstream docs, and `pytest` tests instead.
  - Fallback `nix eval` queries for dynamic option sets:
    `nix eval --json --impure --expr 'let eval = import <nixpkgs/nixos/lib/eval-config.nix> { modules = []; }; in builtins.attrNames (eval.options.<path>.type.getSubOptions [])'`
- **Option Mapping Rules**:
  - Shared options (like `boot.loader.timeout`) belong in shared top-level modules, not inside specific sub-modules.
  - Do not create NixOS-specific attributes for target system settings (e.g. `timeout` in `loader.conf` maps to `boot.loader.timeout`, NOT `boot.loader.systemd-boot.configurationLimit`).
  - Auto-detected settings (like Windows on the same ESP) should not generate redundant config.
  - **Package lists use `nix_with_expr`**: Whenever emitting a list of Nix packages (e.g. `plugins`, `extraPackages`, `shells`, `systemPackages`), use `nix_with_expr("pkgs", [nix_raw(pkg) for pkg in ...])` — or a narrower package-set scope like `nix_with_expr("pkgs.obs-studio-plugins", ...)` / `nix_with_expr("pkgs.tmuxPlugins", ...)` when all items come from one set — and annotate the option as `Any = option(arguments={"pkgs"})` instead of repeating `pkgs.` on each item (`[nix_raw("pkgs.foo"), ...]`).
- **Default-Values Policy**:
  1. Always assign the actual observed value on the `NixModule` unconditionally (e.g. `mod.autoStart = enabled`, `mod.histSize = hist_size`). Never write manual default-avoidance guards in scanners (e.g. `if not enabled: mod.autoStart = False` or `if hist_size != 2000:`), because an upstream NixOS default flip will silently break the scanner. Declare static upstream NixOS defaults on the `NixModule` contract via `option(..., nix_default=...)` (scaffolded by `nix-scribe-gen`, validated by `pytest -m meta`) and let the post-scan `--defaults keep-enable|strip|comment|keep` filter strip matching defaults.
  2. Emit top-level `enable = false` only when NixOS defaults `enable = true` and the source system explicitly disabled or masked it.
  3. Do not try to deduplicate indirect NixOS `mkDefault` chains across unrelated scanners.

## Testing Standards
- **Filesystem-backed Tests**: Use `pytest`'s `tmp_path` fixture for all module and parser tests.
    - Do **not** mock filesystem functions or `SystemContext` methods (`path_exists`, `read_file`, `systemctl.is_enabled`, `find_executable_path`) — all of them are filesystem-backed.
    - Manually create the required directory structure, config files, binaries (`usr/bin/<name>`), and systemd unit files/symlinks (`usr/lib/systemd/system/<unit>` + `etc/systemd/system/*.wants/<unit>`) within `tmp_path`.
    - Pass `tmp_path` to `SystemContext(root=tmp_path)`.
- **Mocking Strategy**: Only mock true external boundaries outside the target filesystem (e.g., network requests, `subprocess` calls in dev tools, or `pkgmap` in offline unit tests).
- **Verification Gates**:
    - Fast unit tests: `pytest` (excludes `meta` and `nix_eval` by default).
    - Contract metatest: `NIX_SCRIBE_META_MODULES=<contract.py> pytest -m meta -v`.
    - Real NixOS evaluation: `pytest -m nix_eval -v` (or `nix-scribe-eval <path>`).
- **Integration Tests**: Use the `sample_root` fixture in `tests/conftest.py` (or real container rootfs snapshots via `nix/testing.nix`) rather than static checked-in system roots.

## Git & Workflow
- **Commit Messages**: Prefer concise, lowercase messages (e.g., `fix: ...`, `feat: ...`, `docs: ...`, `style: ...`, `refactor: ...`). Focus on the "what" and "why".
- **Isolated Feature Branches & PRs**: Create separate git branches and PRs for each distinct feature or refactoring. Do not mix unrelated documentation or refactoring into module feature branches.
- **PR Description Standard**: Keep PR descriptions short and scannable in ~15 seconds. Never include file-by-file change lists (already in GitHub's *Files changed* tab), test function name lists, pasted CLI/`pytest`/`ruff` stdout, or filler/intro paragraphs.
    - For module PRs, use this structure:
        1. 1-line summary + `claims` + issue link (`Part of #...` / `Closes #...`).
        2. **Mapped Options** table (`Option | Source | Notes`).
        3. **Decisions & Caveats** — only non-obvious trade-offs, omitted options, or guarded NixOS assertions (max 3 bullets; omit section if none).
        4. **Example Output** — short 5–10 line generated `.nix` snippet.
        5. 1-line **Checks** summary (`**Checks:** ruff ✓ | pytest (N passed) ✓ | meta ✓ | nix_eval (N passed) ✓`).
- **Granular File Edits**: ALWAYS use targeted line edit tools (`replace_file_content`) to edit existing files and preserve diff views. NEVER use full-file overwrite tools (`write_to_file`) on existing files.
- **Tooling**: Always use `ruff check --fix` and `ruff format` before finalizing changes. Run `pytest` inside the devShell to ensure all tests pass.
- **Proactiveness**: If a bug is found in core libraries (like `ConfigReader`) during module development, fix it at the source rather than working around it in the module.

## Directory Structure
- `src/nix_scribe/modules/nixos/`: Declarative `NixModule` contracts organized by NixOS category.
- `src/nix_scribe/scanners/`: Single-stage `Scanner` implementations organized by category.
- `src/nix_scribe/export/`: Deterministic `SystemConfiguration` IR, Nix AST/folder/renderer, and pluggable exporters (`classic`, `flake`, `flake-parts`).
- `src/nix_scribe/lib/`: Core logic (`nix_module.py`, `emitter.py`, `claims.py`, `state.py`, `di.py`, `introspection.py`, `scanner.py`, `config_reader.py`, `asset.py`).
- `src/nix_scribe/lib/parsers/`: Dedicated parser implementations.
- `src/nix_scribe/lib/packages/`: Package managers (`managers/`), models, and resolvers.
- `src/nix_scribe/cli/`: CLI entrypoint (`main.py`), arguments (`arguments.py`), UI (`ui.py`), and logging (`logger.py`).
- `tools/src/nix_scribe_tools/`: Dev-only workspace member (`gen/`, `probe/`, `eval/`, `nixpkgs_data.py`, `introspection.py`, `nix_literal.py`), exposed in `nix/shell.nix` only.
- `tests/scanners/`: Unit tests for individual scanners using `tmp_path`.
- `tests/export/`: Tests for IR, folder, renderer, and exporters.
- `tests/tools/`: Offline unit tests for dev tools.
- `tests/lib/`: Unit tests for core library and parser implementations.
- `tests/lib/packages/`: Unit tests for package managers and resolvers.
- `tests/systems/`: Static system roots for integration testing.
