# Contributing

Contributions are welcome! Please keep changes focused, follow the patterns below, and verify with `ruff` and `pytest` before opening a PR.

## How to Add a Module

A module in `nix-scribe` consists of two parts:
1. **Declarative Contract (`NixModule`)**: Lives in `src/nix_scribe/modules/nixos/<category>/<name>.py`. Defines the schema, NixOS defaults (`nix_default=...`), secret markers (`secret=True`), and claims.
2. **Scanner (`Scanner`)**: Lives in `src/nix_scribe/scanners/<category>/<name>.py`. Pure filesystem inspection that populates the declarative contract.

### Example Contract & Scanner

For simple enable-only modules, prefer `presence_scanner(...)` — this is how `programs.hyprland` is actually implemented:

```python
# src/nix_scribe/modules/nixos/programs/hyprland.py

from nix_scribe.lib.nix_module import NixModule, option


class Hyprland(NixModule, prefix="programs.hyprland", claims={"hyprland"}):
    """Hyprland compositor"""

    enable: bool = option(nix_default=False)
```

```python
# src/nix_scribe/scanners/programs/hyprland.py

from nix_scribe.lib.scanner import presence_scanner
from nix_scribe.modules.nixos.programs.hyprland import Hyprland

hyprland = presence_scanner("programs.hyprland", Hyprland, binaries=("Hyprland",))
```

When you need custom parsing or conditional logic, instantiate `Scanner` directly and decorate `scan(...)` with `@<scanner>.scanner()`:

```python
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.scanner import Scanner
from nix_scribe.modules.nixos.programs.example import Example

example = Scanner("programs.example")


@example.scanner()
def scan(context: SystemContext) -> Example | None:
    content = context.read_optional_file("/etc/example.conf")
    if content is None:
        return None

    return Example(enable=True)
```

### Discovering Options & Distro Paths

Inside the Nix dev shell, use the built-in helper CLIs instead of guessing NixOS options or config paths:
- `nix-scribe-gen <prefix> --inspect` — inspect authoritative NixOS options and upstream nixpkgs declarations.
- `nix-scribe-probe <pkg>` — inspect cross-distro `/etc/**` paths, default configs, and systemd units across Ubuntu, Fedora, and Arch.
- `nix-scribe-eval <path>` — evaluate generated Nix configuration against real NixOS modules.

---

## Architecture Overview

`nix-scribe` scans system state and generates corresponding NixOS configuration. The entry point is in [src/nix_scribe/nixscribe.py](./src/nix_scribe/nixscribe.py).

The execution flow:
1. **Scanner Discovery**: `ScannerLoader` imports all scanners from `src/nix_scribe/scanners/` and any external plugins passed via `--plugin` or entry points.
2. **Scheduling**: `NixScribe` sorts active scanners deterministically by `(scanner.phase, name)`.
3. **Scanning & Dependency Injection**: `NixScribe` injects each scanner's requested dependencies by type (`SystemContext`, `ClaimRegistry`, `ScanState`, or 0 arguments), records deeply frozen `NixModule` snapshots into the per-run `ScanState`, and registers typed claims into `ScanState.claims`.
4. **Post-scan Filtering & Export**: Default-value filtering (`--defaults`) and secret handling (`--secrets`) transform the `SystemConfiguration` IR, then exporters (`classic`, `flake`, `flake-parts`) render `.nix` files.

### The Scanner & SystemContext

Scanners collect state from the target system and return populated `NixModule` instances.

- **Filesystem-only scanning**: Never invoke host shell binaries (`mount`, `systemctl`, `stat`). Use `SystemContext` helpers (`path_exists`, `is_file`, `is_dir`, `is_masked`, `read_file`, `read_optional_file`, `read_file_bytes`, `list_directory`, `list_files`, `glob`, `find_executable_path`, `systemctl`, `user_systemctl`). This keeps scanning safe on mounted offline root directories.
- **Path constants**: Define paths at the top of the scanner file (e.g. `CONFIG_PATH = "/etc/example.conf"`).
- **Reusable parsers**: Place format-pure parse functions in `src/nix_scribe/lib/parsers/<name>.py` with unit tests in `tests/lib/test_<name>_parser.py`. Keep NixOS option mapping inside the scanner.
- **Merged configs**: When configs are split across files and drop-in directories (like `/etc/sudoers` and `/etc/sudoers.d/`), instantiate `ConfigReader(context, parse_func)` and call `read_merge_configs_from_paths_list([FILE_PATH, DIR_PATH])`. `ConfigReader` handles I/O, parse errors, and deep merging internally.
- **Always emit observed values**: Do not guard assignments against NixOS defaults in scanners. Declare static upstream defaults via `option(..., nix_default=...)` on the contract and let `--defaults` filter them after scanning.

### Declarative Contracts (`NixModule`)

- **Option Definitions**: Declare options via `option(...)` with their natural Python types (`enable: bool = option(nix_default=False)`, `port: int = option(nix_default=22)`, `servers: list[str] = option()`).
- **Never use `| None` in option typehints**: All options are presence-driven and implicitly default to unconfigured (`None` for scalars, empty collection factories for lists/dicts/sets).
- **Secrets**: Mark sensitive options (such as password hashes or keys) with `option(..., secret=True)` so `--secrets redact|strip|include` handles them automatically.
- **Package & Resource Claiming**: Declare claimed packages statically on `NixModule(..., claims={"pkg"})`, on individual options `option(..., claims={"pkg"})` (skipped automatically when the option value is `False`), or dynamically via `mod.claim("pkg")`. Plain strings are sugar for `PackageClaim("<pkg>")`, alongside typed `Claim` subclasses like `PortClaim` (`networking.firewall`) and `SysctlClaim` (`boot.sysctl`). Claims are collected per run in `ScanState.claims` (`ClaimRegistry`), keeping `SystemContext`/`PackageState` read-only and lazy.

### Execution Phases & `ScanState`

Scanners can set an execution phase when instantiated:
- `ScannerPhase.NORMAL` (50): Default. Standard scanners run here.
- `ScannerPhase.LATE` (100): Runs after standard scanners. Used by consumers such as `environment.system_packages`, `networking.firewall`, and `boot.sysctl` to subtract claimed packages, ports, or sysctl keys after earlier scanners have executed.

`LATE` scanners can request `claims: ClaimRegistry | None = None` or `state: ScanState | None = None` via type annotations. `ScanState` exposes type-indexed, read-only results (`state.get(ModuleType)`, `state.of_type(ModuleType)`, `state.has(ModuleType)`) whose `NixModule` instances are deeply frozen after emission.

```python
system_packages = Scanner("environment.system_packages", phase=ScannerPhase.LATE)
```

Values can use helper types from `nix_scribe.export`:
- `nix_raw("pkgs.foo")`: Emits raw Nix expressions.
- `nix_with_expr("pkgs", [...])`: Emits `with pkgs; [ ... ]` package lists (annotate the option as `Any = option(arguments={"pkgs"})`).
- `nix_annotated(expr, "text", inline=True)`: Pairs a Nix value with a dynamic block or inline comment.
- `InlineComment("text")`: Emits standalone comments inside lists.
- `Asset(target_filename, content)`: Writes in-memory file assets (like wallpapers, certificates, or logs) into the generated config directory.

---

## Development Workflow

### Development Shell

Use the Nix development shell:
```bash
nix develop
```

Or enable `direnv`:
```bash
direnv allow
```

### Testing

Write unit tests using pytest's `tmp_path` fixture:
- Create simulated filesystem files, binaries (`usr/bin/<name>`), and systemd units/symlinks (`usr/lib/systemd/system/<unit>` + `etc/systemd/system/*.wants/<unit>`) in `tmp_path`.
- Pass `tmp_path` to `SystemContext(root=tmp_path)`.
- Do not mock filesystem methods (`path_exists`, `read_file`, `find_executable_path`, `systemctl`) — they are all filesystem-backed.
- Mock only true external boundaries (network requests, `subprocess` in dev tools, or `pkgmap` in offline unit tests).

Run tests:
```bash
# Fast unit tests (excludes meta and nix_eval by default)
direnv exec . pytest

# Validate a contract against upstream nixpkgs options.json
NIX_SCRIBE_META_MODULES=src/nix_scribe/modules/nixos/<category>/<name>.py direnv exec . pytest -m meta -v

# Evaluate generated configs against real NixOS modules
direnv exec . pytest -m nix_eval -v
```

### Linting and Formatting

Run `ruff` before committing:
```bash
direnv exec . ruff check --fix
direnv exec . ruff format
```

### Type Hints

Use standard lowercase types for type hints (`list[str]`, `dict[str, Any]`, `tuple[int, ...]`) instead of importing `List` or `Dict` from `typing`. Provide type hints on all public functions.
