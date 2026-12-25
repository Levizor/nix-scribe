from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.programs.firefox import firefox
from nix_scribe.tools.eval import NixEvalResult

POLICIES_JSON = """\
{
  "policies": {
    "DisableTelemetry": true,
    "DisablePocket": true,
    "Homepage": {
      "URL": "https://nixos.org",
      "Locked": false
    }
  }
}
"""


def test_firefox_scanner_is_discovered() -> None:
    scanners = ScannerLoader().discover()
    assert "programs.firefox" in scanners


def test_firefox_empty_root(tmp_path: Path) -> None:
    assert firefox.scan(SystemContext(tmp_path)) is None


def test_firefox_policies_without_binary_returns_none(tmp_path: Path) -> None:
    policies_dir = tmp_path / "etc/firefox/policies"
    policies_dir.mkdir(parents=True)
    (policies_dir / "policies.json").write_text(POLICIES_JSON, encoding="utf-8")

    assert firefox.scan(SystemContext(tmp_path)) is None


def test_firefox_binary_only(tmp_path: Path) -> None:
    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "firefox").touch()

    mod = firefox.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.policies == {}
    assert mod.resolve_claims() == {"firefox"}

    cfg = emit_config(mod, source="programs.firefox", prefix=mod.prefix)
    assert cfg.get(("programs", "firefox", "enable")).value is True
    assert cfg.get(("programs", "firefox", "policies")) is None


def test_firefox_with_policies(tmp_path: Path) -> None:
    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "firefox").touch()

    policies_dir = tmp_path / "etc/firefox/policies"
    policies_dir.mkdir(parents=True)
    (policies_dir / "policies.json").write_text(POLICIES_JSON, encoding="utf-8")

    mod = firefox.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.policies == {
        "DisableTelemetry": True,
        "DisablePocket": True,
        "Homepage": {"URL": "https://nixos.org", "Locked": False},
    }
    assert mod.resolve_claims() == {"firefox"}

    cfg = emit_config(mod, source="programs.firefox", prefix=mod.prefix)
    assert cfg.get(("programs", "firefox", "enable")).value is True
    assert (
        cfg.get(("programs", "firefox", "policies", "DisableTelemetry")).value is True
    )
    assert cfg.get(("programs", "firefox", "policies", "DisablePocket")).value is True
    assert (
        cfg.get(("programs", "firefox", "policies", "Homepage", "URL")).value
        == "https://nixos.org"
    )
    assert (
        cfg.get(("programs", "firefox", "policies", "Homepage", "Locked")).value
        is False
    )


def test_firefox_ignores_invalid_or_empty_policies(tmp_path: Path) -> None:
    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "firefox").touch()

    policies_dir = tmp_path / "etc/firefox/policies"
    policies_dir.mkdir(parents=True)
    policies_file = policies_dir / "policies.json"

    for content in (
        "{not valid json",
        "{}",
        '{"policies": {}}',
        '{"policies": []}',
    ):
        policies_file.write_text(content, encoding="utf-8")
        mod = firefox.scan(SystemContext(tmp_path))
        assert mod is not None
        assert mod.enable is True
        assert mod.policies == {}


@pytest.mark.nix_eval
def test_firefox_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    bin_dir = tmp_path / "usr/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "firefox").touch()

    policies_dir = tmp_path / "etc/firefox/policies"
    policies_dir.mkdir(parents=True)
    (policies_dir / "policies.json").write_text(POLICIES_JSON, encoding="utf-8")

    mod = firefox.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
