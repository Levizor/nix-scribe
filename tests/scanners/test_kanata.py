from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.asset import Asset
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.services.kanata import kanata
from nix_scribe.tools.eval import NixEvalResult

SAMPLE_KBD = """\
(defcfg
  process-unmapped-keys yes
)

(defsrc
  caps
)

(deflayer default
  (tap-hold 100 100 caps lctl)
)
"""

SECOND_KBD = """\
(defsrc
  esc
)

(deflayer default
  grv
)
"""


def _enable_unit(
    root: Path,
    unit_name: str,
    *,
    template_name: str | None = None,
) -> None:
    unit_dir = root / "usr" / "lib" / "systemd" / "system"
    unit_dir.mkdir(parents=True, exist_ok=True)
    target_unit = template_name or unit_name
    unit_file = unit_dir / target_unit
    unit_file.write_text(
        "[Unit]\nDescription=Kanata keyboard remapper\n", encoding="utf-8"
    )

    wants_dir = root / "etc" / "systemd" / "system" / "multi-user.target.wants"
    wants_dir.mkdir(parents=True, exist_ok=True)
    (wants_dir / unit_name).symlink_to(f"/usr/lib/systemd/system/{target_unit}")


def _write_kbd(root: Path, filename: str, content: str) -> None:
    conf_dir = root / "etc" / "kanata"
    conf_dir.mkdir(parents=True, exist_ok=True)
    (conf_dir / filename).write_text(content, encoding="utf-8")


def test_kanata_scanner_empty(tmp_path: Path) -> None:
    assert kanata.scan(SystemContext(tmp_path)) is None


def test_kanata_scanner_discovered_by_loader() -> None:
    scanners = ScannerLoader().discover()
    assert "services.kanata" in scanners


def test_kanata_scanner_service_enabled_without_config(tmp_path: Path) -> None:
    _enable_unit(tmp_path, "kanata.service")

    mod = kanata.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert not mod.keyboards
    assert mod.resolve_claims() == {"kanata"}

    cfg = emit_config(mod, source="services.kanata", prefix=mod.prefix)
    assert cfg.get(("services", "kanata", "enable")).value is True
    assert cfg.get(("services", "kanata", "keyboards")) is None


def test_kanata_scanner_template_unit_enabled(tmp_path: Path) -> None:
    _enable_unit(tmp_path, "kanata@default.service", template_name="kanata@.service")
    _write_kbd(tmp_path, "default.kbd", SAMPLE_KBD)

    mod = kanata.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert set(mod.keyboards.keys()) == {"default"}
    assert mod.keyboards["default"].configFile == Asset(
        "kanata-default.kbd", SAMPLE_KBD
    )


def test_kanata_scanner_config_only_emits_assets(tmp_path: Path) -> None:
    _write_kbd(tmp_path, "laptop.kbd", SAMPLE_KBD)
    _write_kbd(tmp_path, "external.kbd", SECOND_KBD)
    _write_kbd(tmp_path, "empty.kbd", "   \n\t\n")
    _write_kbd(tmp_path, "notes.txt", "ignored")
    _write_kbd(tmp_path, ".kbd", "ignored")

    mod = kanata.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert set(mod.keyboards.keys()) == {"laptop", "external"}
    assert mod.keyboards["laptop"].configFile == Asset("kanata-laptop.kbd", SAMPLE_KBD)
    assert mod.keyboards["external"].configFile == Asset(
        "kanata-external.kbd", SECOND_KBD
    )

    cfg = emit_config(mod, source="services.kanata", prefix=mod.prefix)
    assert cfg.get(("services", "kanata", "enable")).value is True
    assert cfg.get(
        ("services", "kanata", "keyboards", "laptop", "configFile")
    ).value == Asset("kanata-laptop.kbd", SAMPLE_KBD)
    assert cfg.get(
        ("services", "kanata", "keyboards", "external", "configFile")
    ).value == Asset("kanata-external.kbd", SECOND_KBD)


def test_kanata_scanner_ignores_only_empty_or_non_kbd(tmp_path: Path) -> None:
    _write_kbd(tmp_path, "empty.kbd", "\n  \n")
    _write_kbd(tmp_path, "readme.md", "not a kbd")

    assert kanata.scan(SystemContext(tmp_path)) is None


def test_kanata_scanner_ignores_masked_unit(tmp_path: Path) -> None:
    _enable_unit(tmp_path, "kanata.service")
    masked = tmp_path / "etc" / "systemd" / "system" / "kanata.service"
    masked.parent.mkdir(parents=True, exist_ok=True)
    masked.symlink_to("/dev/null")

    assert kanata.scan(SystemContext(tmp_path)) is None


@pytest.mark.nix_eval
def test_kanata_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _enable_unit(tmp_path, "kanata.service")
    _write_kbd(tmp_path, "default.kbd", SAMPLE_KBD)

    mod = kanata.scan(SystemContext(tmp_path))
    assert mod is not None
    result = assert_nix_evaluates(mod)
    assert result.ok, result.stderr
