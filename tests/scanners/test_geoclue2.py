from collections.abc import Callable
from pathlib import Path

import pytest
from nix_scribe_tools.eval import NixEvalResult

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.loader import ScannerLoader
from nix_scribe.modules.nixos.services.geoclue2 import Geoclue2
from nix_scribe.scanners.services.geoclue2 import geoclue2

REALISTIC_CONFIG = """\
# Configuration file for Geoclue
[agent]
whitelist=geoclue-demo-agent;gnome-shell;io.elementary.desktop.agent-geoclue2

[ip]
enable=true
method=ichnaea

[network-nmea]
enable=false

[3g]
enable=true

[cdma]
enable=false

[modem-gps]
enable=true

[wifi]
enable=true
url=https://location.example.org/v1/geolocate
submit-data=true
submission-url=https://location.example.org/v2/geosubmit
submission-nick=my-nick

[static-source]
enable=false

[com.github.app]
allowed=true
system=false
users=1000;1001

[incomplete.app]
allowed=true
"""


def _install_unit(root: Path) -> None:
    unit_dir = root / "usr" / "lib" / "systemd" / "system"
    unit_dir.mkdir(parents=True, exist_ok=True)
    (unit_dir / "geoclue.service").write_text(
        "[Unit]\nDescription=Location Lookup Service\n", encoding="utf-8"
    )


def _write_config(root: Path, content: str, *, dropin_name: str | None = None) -> None:
    if dropin_name is None:
        conf_dir = root / "etc" / "geoclue"
        conf_dir.mkdir(parents=True, exist_ok=True)
        (conf_dir / "geoclue.conf").write_text(content, encoding="utf-8")
    else:
        dropin_dir = root / "etc" / "geoclue" / "conf.d"
        dropin_dir.mkdir(parents=True, exist_ok=True)
        (dropin_dir / dropin_name).write_text(content, encoding="utf-8")


def test_geoclue2_empty_returns_none(tmp_path: Path) -> None:
    assert geoclue2.scan(SystemContext(tmp_path)) is None


def test_geoclue2_unit_without_config(tmp_path: Path) -> None:
    _install_unit(tmp_path)
    mod = geoclue2.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.enable is True
    assert mod.resolve_claims() == {"geoclue2"}


def test_geoclue2_scans_config_and_ignores_ip_and_incomplete_app(
    tmp_path: Path,
) -> None:
    _install_unit(tmp_path)
    _write_config(tmp_path, REALISTIC_CONFIG)

    mod = geoclue2.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.enableDemoAgent is True
    assert mod.whitelistedAgents == [
        "gnome-shell",
        "io.elementary.desktop.agent-geoclue2",
    ]
    assert mod.enableNmea is False
    assert mod.enable3G is True
    assert mod.enableCDMA is False
    assert mod.enableModemGPS is True
    assert mod.enableWifi is True
    assert mod.geoProviderUrl == "https://location.example.org/v1/geolocate"
    assert mod.submitData is True
    assert mod.submissionUrl == "https://location.example.org/v2/geosubmit"
    assert mod.submissionNick == "my-nick"
    assert mod.enableStatic is None
    assert set(mod.appConfig.keys()) == {"com.github.app"}
    app = mod.appConfig["com.github.app"]
    assert app.isAllowed is True
    assert app.isSystem is False
    assert app.users == ["1000", "1001"]

    cfg = emit_config(mod, source="services.geoclue2", prefix=mod.prefix)
    assert cfg.get(("services", "geoclue2", "enable")).value is True
    assert cfg.get(("services", "geoclue2", "enableCDMA")).value is False
    assert cfg.get(("services", "geoclue2", "submitData")).value is True


def test_geoclue2_dropin_overrides_demo_agent_and_wifi(tmp_path: Path) -> None:
    _install_unit(tmp_path)
    _write_config(tmp_path, REALISTIC_CONFIG)
    _write_config(
        tmp_path,
        "[agent]\nwhitelist=gnome-shell\n\n[wifi]\nurl=https://override.example/v1\n",
        dropin_name="99-override.conf",
    )

    mod = geoclue2.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enableDemoAgent is False
    assert mod.whitelistedAgents == ["gnome-shell"]
    assert mod.geoProviderUrl == "https://override.example/v1"


def test_geoclue2_static_source_requires_valid_geolocation(tmp_path: Path) -> None:
    _install_unit(tmp_path)
    _write_config(tmp_path, "[static-source]\nenable=true\n")

    mod_missing = geoclue2.scan(SystemContext(tmp_path))
    assert mod_missing is not None
    assert mod_missing.enableStatic is None

    (tmp_path / "etc" / "geolocation").write_text(
        "47.3769\n8.5417\n408\n100.5\n", encoding="utf-8"
    )
    mod = geoclue2.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enableStatic is True
    assert mod.staticLatitude == 47.3769
    assert mod.staticLongitude == 8.5417
    assert mod.staticAltitude == 408
    assert mod.staticAccuracy == 100.5


def test_geoclue2_discovered_by_loader() -> None:
    scanners = ScannerLoader().discover()
    assert "services.geoclue2" in scanners


def test_geoclue2_preserves_single_numeric_app_user(tmp_path: Path) -> None:
    _install_unit(tmp_path)
    _write_config(
        tmp_path, "[com.example.app]\nallowed=true\nsystem=false\nusers=1000\n"
    )

    mod = geoclue2.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.appConfig["com.example.app"].users == ["1000"]


@pytest.mark.nix_eval
def test_geoclue2_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _install_unit(tmp_path)
    _write_config(tmp_path, REALISTIC_CONFIG)

    mod = geoclue2.scan(SystemContext(tmp_path))
    assert isinstance(mod, Geoclue2)
    assert assert_nix_evaluates(mod).ok


@pytest.mark.nix_eval
def test_geoclue2_static_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _install_unit(tmp_path)
    _write_config(tmp_path, "[static-source]\nenable=true\n")
    (tmp_path / "etc" / "geolocation").write_text(
        "47.3769\n8.5417\n408\n100.5\n", encoding="utf-8"
    )

    mod = geoclue2.scan(SystemContext(tmp_path))
    assert isinstance(mod, Geoclue2)
    assert assert_nix_evaluates(mod).ok
