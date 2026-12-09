---
name: module-testing
description: Guide and patterns for writing unit tests, Nixpkgs contract metatests, and NixOS evaluation tests for nix-scribe parsers and modules.
---

# Module & Parser Testing Guide

All `nix-scribe` scanner tests must be filesystem-backed using `pytest`'s `tmp_path` fixture, backed by upstream contract metatests (`-m meta`) and real NixOS module evaluation (`-m nix_eval`).

## Testing Rules & Standards
1. **Use `tmp_path` Fixture**: Always build realistic mock directory layouts inside `tmp_path` (informed by `nix-scribe-probe` and official upstream docs).
2. **No Filesystem Mocking**: Do **not** mock filesystem functions (`os.path.exists`, `open`, `Path.read_text`).
3. **Allowed Mocks**: Only mock non-filesystem interactions (e.g. `context.systemctl.is_enabled`, `context.find_executable_path`).
4. **Fast Default Suite**: Default `pytest` skips `meta` and `nix_eval` and must stay fast (~1–2s, zero Nix subprocesses).

## Unit & NixOS Eval Test Template (`tests/scanners/test_my_service.py`)

```python
from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.scanners.services.my_service import my_service
from nix_scribe.tools.eval import NixEvalResult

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

## Verification Gates

Run all four gates before finalizing module or scanner changes:

```bash
# 1. Lint & format
direnv exec . ruff check --fix
direnv exec . ruff format
direnv exec . ruff check
direnv exec . ruff format --check

# 2. Fast unit test suite
direnv exec . pytest

# 3. Nixpkgs contract metatest (option paths & package claims vs options.json / packages.json)
NIX_SCRIBE_META_MODULES=src/nix_scribe/modules/nixos/<category>/<name>.py direnv exec . pytest -m meta -v

# 4. Real NixOS module evaluation (types, enums, assets, assertions via eval-config.nix)
direnv exec . pytest tests/scanners/test_<name>.py -m nix_eval -v
```

You can also evaluate any exported directory or standalone `.nix` file directly from the CLI:
```bash
direnv exec . nix-scribe-eval path/to/exported-config
```
