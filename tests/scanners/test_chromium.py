import json
from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.scanners.programs.chromium import chromium
from nix_scribe.tools.eval import NixEvalResult


def test_chromium_empty_returns_none(tmp_path: Path) -> None:
    assert chromium.scan(SystemContext(tmp_path)) is None


def test_chromium_binary_only_returns_none(tmp_path: Path) -> None:
    bin_dir = tmp_path / "usr" / "bin"
    bin_dir.mkdir(parents=True)
    for name in ("chromium", "chromium-browser"):
        exe = bin_dir / name
        exe.write_text("#!/bin/sh\n", encoding="utf-8")
        exe.chmod(0o755)

    assert chromium.scan(SystemContext(tmp_path)) is None


def test_chromium_fedora_defaults_ignored(tmp_path: Path) -> None:
    etc_dir = tmp_path / "etc" / "chromium"
    etc_dir.mkdir(parents=True)
    (etc_dir / "master_preferences").write_text(
        json.dumps({"homepage": "https://fedoraproject.org/start"}),
        encoding="utf-8",
    )
    (etc_dir / "chromium.conf").write_text(
        'CHROMIUM_FLAGS="--force-dark-mode"\n',
        encoding="utf-8",
    )

    assert chromium.scan(SystemContext(tmp_path)) is None


def test_chromium_managed_policies(tmp_path: Path) -> None:
    managed_dir = tmp_path / "etc" / "chromium" / "policies" / "managed"
    managed_dir.mkdir(parents=True)
    (managed_dir / "00-base.json").write_text(
        json.dumps(
            {
                "HomepageLocation": "https://example.org",
                "DefaultSearchProviderEnabled": True,
                "DefaultSearchProviderSearchURL": "https://example.org/search?q={searchTerms}",
                "DefaultSearchProviderSuggestURL": "https://example.org/suggest?q={searchTerms}",
                "ExtensionInstallForcelist": [
                    "cjpalhdlnbpafiamejdnhcphjbkeiagm",
                ],
                "BrowserSignin": 0,
            }
        ),
        encoding="utf-8",
    )
    (managed_dir / "10-extra.json").write_text(
        json.dumps(
            {
                "SyncDisabled": True,
                "PasswordManagerEnabled": False,
                "SpellcheckLanguage": ["en-US", "de"],
            }
        ),
        encoding="utf-8",
    )
    (managed_dir / "README.txt").write_text("ignored", encoding="utf-8")

    mod = chromium.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.homepageLocation == "https://example.org"
    assert mod.defaultSearchProviderEnabled is True
    assert (
        mod.defaultSearchProviderSearchURL
        == "https://example.org/search?q={searchTerms}"
    )
    assert (
        mod.defaultSearchProviderSuggestURL
        == "https://example.org/suggest?q={searchTerms}"
    )
    assert mod.extensions == ["cjpalhdlnbpafiamejdnhcphjbkeiagm"]
    assert mod.extraOpts == {
        "BrowserSignin": 0,
        "SyncDisabled": True,
        "PasswordManagerEnabled": False,
        "SpellcheckLanguage": ["en-US", "de"],
    }
    assert mod.resolve_claims() == set()

    cfg = emit_config(mod, source="programs.chromium", prefix=mod.prefix)
    assert cfg.get(("programs", "chromium", "enable")).value is True
    assert (
        cfg.get(("programs", "chromium", "homepageLocation")).value
        == "https://example.org"
    )
    assert cfg.get(("programs", "chromium", "extensions")).value == [
        "cjpalhdlnbpafiamejdnhcphjbkeiagm"
    ]


def test_chromium_recommended_initial_prefs_and_plasma(tmp_path: Path) -> None:
    rec_dir = tmp_path / "etc" / "chromium" / "policies" / "recommended"
    rec_dir.mkdir(parents=True)
    (rec_dir / "defaults.json").write_text(
        json.dumps({"RestoreOnStartup": 1}),
        encoding="utf-8",
    )

    prefs_path = tmp_path / "etc" / "chromium" / "initial_preferences"
    prefs_path.write_text(
        json.dumps({"first_run_tabs": ["https://nixos.org/"]}),
        encoding="utf-8",
    )

    nmh_dir = tmp_path / "etc" / "chromium" / "native-messaging-hosts"
    nmh_dir.mkdir(parents=True)
    (nmh_dir / "org.kde.plasma.browser_integration.json").write_text(
        json.dumps({"name": "org.kde.plasma.browser_integration"}),
        encoding="utf-8",
    )

    mod = chromium.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.extraOptsRecommended == {"RestoreOnStartup": 1}
    assert mod.initialPrefs == {"first_run_tabs": ["https://nixos.org/"]}
    assert mod.enablePlasmaBrowserIntegration is True
    assert mod.extraOpts == {}


def test_chromium_plasma_opt_chrome_path(tmp_path: Path) -> None:
    nmh_dir = tmp_path / "etc" / "opt" / "chrome" / "native-messaging-hosts"
    nmh_dir.mkdir(parents=True)
    (nmh_dir / "org.kde.plasma.browser_integration.json").write_text(
        json.dumps({"name": "org.kde.plasma.browser_integration"}),
        encoding="utf-8",
    )

    mod = chromium.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.enablePlasmaBrowserIntegration is True


def test_chromium_malformed_json_and_wrong_types(tmp_path: Path) -> None:
    managed_dir = tmp_path / "etc" / "chromium" / "policies" / "managed"
    managed_dir.mkdir(parents=True)
    (managed_dir / "broken.json").write_text("{not valid json", encoding="utf-8")
    (managed_dir / "types.json").write_text(
        json.dumps(
            {
                "HomepageLocation": 123,
                "ExtensionInstallForcelist": ["ok", 42],
            }
        ),
        encoding="utf-8",
    )

    mod = chromium.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.homepageLocation is None
    assert mod.extensions == []
    assert mod.extraOpts == {
        "HomepageLocation": 123,
        "ExtensionInstallForcelist": ["ok", 42],
    }


def test_chromium_scanner_discovered() -> None:
    scanners = ScannerLoader().discover()
    assert "programs.chromium" in scanners


@pytest.mark.nix_eval
def test_chromium_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    managed_dir = tmp_path / "etc" / "chromium" / "policies" / "managed"
    managed_dir.mkdir(parents=True)
    (managed_dir / "policy.json").write_text(
        json.dumps(
            {
                "HomepageLocation": "https://nixos.org",
                "DefaultSearchProviderEnabled": True,
                "DefaultSearchProviderSearchURL": "https://example.org/search?q={searchTerms}",
                "DefaultSearchProviderSuggestURL": "https://example.org/suggest?q={searchTerms}",
                "ExtensionInstallForcelist": ["cjpalhdlnbpafiamejdnhcphjbkeiagm"],
                "BrowserSignin": 0,
                "SyncDisabled": True,
            }
        ),
        encoding="utf-8",
    )
    rec_dir = tmp_path / "etc" / "chromium" / "policies" / "recommended"
    rec_dir.mkdir(parents=True)
    (rec_dir / "rec.json").write_text(
        json.dumps({"RestoreOnStartup": 1}),
        encoding="utf-8",
    )
    (tmp_path / "etc" / "chromium" / "initial_preferences").write_text(
        json.dumps({"first_run_tabs": ["https://nixos.org/"]}),
        encoding="utf-8",
    )
    nmh_dir = tmp_path / "etc" / "chromium" / "native-messaging-hosts"
    nmh_dir.mkdir(parents=True)
    (nmh_dir / "org.kde.plasma.browser_integration.json").write_text(
        json.dumps({"name": "org.kde.plasma.browser_integration"}),
        encoding="utf-8",
    )

    mod = chromium.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
