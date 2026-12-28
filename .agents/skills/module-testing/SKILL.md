---
name: module-testing
description: Guide and patterns for writing unit tests, Nixpkgs contract metatests, and NixOS evaluation tests for nix-scribe parsers and modules.
---

# Module & Parser Testing Guide

All `nix-scribe` scanner tests must be filesystem-backed using `pytest`'s `tmp_path` fixture, backed by upstream contract metatests (`-m meta`) and real NixOS module evaluation (`-m nix_eval`).

## Testing Rules & Standards
1. **Use `tmp_path` Fixture**: Always build realistic mock directory layouts inside `tmp_path` (informed by `nix-scribe-probe` and official upstream docs).
2. **Avoid Mocking `SystemContext`**: Everything on `SystemContext` — including `path_exists`, `read_file`, `list_directory`, `systemctl.is_enabled`, and `find_executable_path` — is filesystem-backed. Create the real files and symlinks inside `tmp_path` instead of mocking them:
   - Enabled systemd unit: create `tmp_path / "usr/lib/systemd/system/<unit>.service"` and symlink `tmp_path / "etc/systemd/system/multi-user.target.wants/<unit>.service"` -> `/usr/lib/systemd/system/<unit>.service`.
   - Installed binary: create `tmp_path / "usr/bin/<bin>"` (or `/usr/sbin/<bin>`).
3. **Only Mock External Boundaries**: Reserve mocks strictly for non-filesystem external boundaries (e.g. network calls or `pkgmap` in dev-tool tests).
4. **Fast Default Suite**: Default `pytest` skips `meta` and `nix_eval` and must stay fast (~1–2s, zero Nix subprocesses).
5. **Check Unset `Any` & Dynamic Defaults**: Options typed as `Any` (such as `nix_with_expr(...)` package lists) default to `None` when unset — assert `is None`, not `== []`. Also verify non-literal/expression defaults explicitly because `pytest -m meta` skips them.

## Unit & NixOS Eval Test Template (`tests/scanners/test_my_service.py`)

```python
from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.scanners.services.my_service import my_service
from nix_scribe_tools.eval import NixEvalResult

MOCK_CONFIG = """\
# /etc/my_service/config.conf
port = 8080
"""


def test_my_service_scanner_empty(tmp_path: Path) -> None:
    context = SystemContext(tmp_path)
    assert my_service.scan(context) is None


def test_my_service_scanner_with_files(tmp_path: Path) -> None:
    conf_dir = tmp_path / "etc" / "my_service"
    conf_dir.mkdir(parents=True)
    (conf_dir / "config.conf").write_text(MOCK_CONFIG, encoding="utf-8")

    context = SystemContext(tmp_path)
    mod = my_service.scan(context)

    assert mod is not None
    assert mod.enable is True
    assert mod.port == 8080
    assert mod.resolve_claims() == {"my-service"}

    cfg = emit_config(mod, source="services.my_service", prefix=mod.prefix)
    assert cfg.get(("services", "myService", "enable")).value is True
    assert cfg.get(("services", "myService", "port")).value == 8080


@pytest.mark.nix_eval
def test_my_service_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    conf_dir = tmp_path / "etc" / "my_service"
    conf_dir.mkdir(parents=True)
    (conf_dir / "config.conf").write_text(MOCK_CONFIG, encoding="utf-8")

    mod = my_service.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
```

## Testing Claims & `ScanState` Consumers

- **Claim helpers on `NixModule`**:
  - `mod.resolve_claims()` returns raw active claims (preserving `str` sugar and typed `Claim` objects).
  - `mod.resolve_package_claims()` returns package attribute names from both `str` sugar and `PackageClaim`.
  - `mod.resolve_typed_claims()` normalizes all active claims to `Claim` instances (`str` → `PackageClaim`).
- **Direct `LATE` consumer unit tests**: Pass a `ClaimRegistry` (e.g. `claims.add(PortClaim("tcp", 22), by="services.openssh")`) or a `ScanState(results=[...])` directly to `scanner.scan(context, claims)` / `scanner.scan(context, state)`. Recorded modules in `ScanState` are deeply frozen (`NixModule.freeze()`).
- **Producer → consumer integration test**: Run `NixScribe(scanners={...}, root_path=tmp_path).scan()` to verify phase ordering, claim propagation, and final emitted options together.

## Verification Gates

Run all four gates before finalizing module or scanner changes *(run directly inside the loaded devShell; prefix with `direnv exec .` only if outside it)*:

```bash
# Lint & format
ruff check --fix
ruff format
ruff check
ruff format --check

# Fast unit test suite
pytest

# Nixpkgs contract metatest (option paths & package claims vs options.json / packages.json)
NIX_SCRIBE_META_MODULES=src/nix_scribe/modules/nixos/<category>/<name>.py pytest -m meta -v

# Real NixOS module evaluation (types, enums, assets, assertions via eval-config.nix)
pytest tests/scanners/test_<name>.py -m nix_eval -v
```

You can also evaluate any exported directory or standalone `.nix` file directly from the CLI:
```bash
nix-scribe-eval path/to/exported-config
```
