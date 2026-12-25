from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.services.keyd import keyd
from nix_scribe.tools.eval import NixEvalResult

DEFAULT_CONF = """\
[ids]
*
-0123:0456

[main]
capslock = overload(control, esc)
rightalt = layer(rightalt)

[rightalt]
h = left
j = down

[control+shift]
h = left
"""

EXTERNAL_CONF = """\
[ids]
1ea7:0907

[main]
esc = capslock
"""


def _enable_keyd_service(root: Path) -> None:
    unit_path = root / "usr" / "lib" / "systemd" / "system" / "keyd.service"
    unit_path.parent.mkdir(parents=True, exist_ok=True)
    unit_path.write_text("[Unit]\nDescription=keyd\n", encoding="utf-8")

    wants_dir = root / "etc" / "systemd" / "system" / "multi-user.target.wants"
    wants_dir.mkdir(parents=True, exist_ok=True)
    (wants_dir / "keyd.service").symlink_to("/usr/lib/systemd/system/keyd.service")


def test_keyd_scanner_discovered() -> None:
    scanners = ScannerLoader().discover()
    assert "services.keyd" in scanners


def test_keyd_scanner_empty(tmp_path: Path) -> None:
    assert keyd.scan(SystemContext(tmp_path)) is None


def test_keyd_scanner_service_enabled_without_configs(tmp_path: Path) -> None:
    _enable_keyd_service(tmp_path)
    mod = keyd.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert not mod.keyboards
    assert mod.resolve_claims() == {"keyd"}


def test_keyd_scanner_with_configs_and_skip_empty(tmp_path: Path) -> None:
    _enable_keyd_service(tmp_path)
    keyd_dir = tmp_path / "etc" / "keyd"
    keyd_dir.mkdir(parents=True)
    (keyd_dir / "default.conf").write_text(DEFAULT_CONF, encoding="utf-8")
    (keyd_dir / "externalKeyboard.conf").write_text(EXTERNAL_CONF, encoding="utf-8")
    (keyd_dir / "empty.conf").write_text("# comment only\n\n", encoding="utf-8")
    (keyd_dir / "notes.txt").write_text(DEFAULT_CONF, encoding="utf-8")

    mod = keyd.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.resolve_claims() == {"keyd"}
    assert set(mod.keyboards.keys()) == {"default", "externalKeyboard"}

    default_kb = mod.keyboards["default"]
    assert default_kb.ids == ["*", "-0123:0456"]
    assert default_kb.settings == {
        "main": {
            "capslock": "overload(control, esc)",
            "rightalt": "layer(rightalt)",
        },
        "rightalt": {
            "h": "left",
            "j": "down",
        },
    }
    assert default_kb.extraConfig == "[control+shift]\nh = left"

    ext_kb = mod.keyboards["externalKeyboard"]
    assert ext_kb.ids == ["1ea7:0907"]
    assert ext_kb.settings == {"main": {"esc": "capslock"}}
    assert ext_kb.extraConfig is None

    cfg = emit_config(mod, source="services.keyd", prefix=mod.prefix)
    assert cfg.get(("services", "keyd", "enable")).value is True
    assert cfg.get(("services", "keyd", "keyboards", "default", "ids")).value == [
        "*",
        "-0123:0456",
    ]
    assert (
        cfg.get(("services", "keyd", "keyboards", "default", "extraConfig")).value
        == "[control+shift]\nh = left"
    )


def test_keyd_scanner_config_without_service_symlink(tmp_path: Path) -> None:
    keyd_dir = tmp_path / "etc" / "keyd"
    keyd_dir.mkdir(parents=True)
    (keyd_dir / "default.conf").write_text(EXTERNAL_CONF, encoding="utf-8")

    mod = keyd.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert list(mod.keyboards.keys()) == ["default"]


@pytest.mark.nix_eval
def test_keyd_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _enable_keyd_service(tmp_path)
    keyd_dir = tmp_path / "etc" / "keyd"
    keyd_dir.mkdir(parents=True)
    (keyd_dir / "default.conf").write_text(DEFAULT_CONF, encoding="utf-8")
    (keyd_dir / "externalKeyboard.conf").write_text(EXTERNAL_CONF, encoding="utf-8")

    mod = keyd.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
