from collections.abc import Callable
from pathlib import Path

import pytest
from nix_scribe_tools.eval import NixEvalResult

from nix_scribe.lib.claims import PortClaim
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.scanners.services.cloudflare_warp import cloudflare_warp

MOCK_UNIT = """\
[Unit]
Description=Cloudflare Zero Trust Client Daemon

[Service]
Type=simple
ExecStart=/usr/bin/warp-svc
StateDirectory=cloudflare-warp

[Install]
WantedBy=multi-user.target
"""


def _enable_warp_unit(tmp_path: Path, *, unit_content: str = MOCK_UNIT) -> None:
    unit_dir = tmp_path / "usr" / "lib" / "systemd" / "system"
    unit_dir.mkdir(parents=True, exist_ok=True)
    unit_file = unit_dir / "warp-svc.service"
    unit_file.write_text(unit_content, encoding="utf-8")

    wants_dir = tmp_path / "etc" / "systemd" / "system" / "multi-user.target.wants"
    wants_dir.mkdir(parents=True, exist_ok=True)
    (wants_dir / "warp-svc.service").symlink_to(
        "/usr/lib/systemd/system/warp-svc.service"
    )


def test_cloudflare_warp_empty(tmp_path: Path) -> None:
    assert cloudflare_warp.scan(SystemContext(tmp_path)) is None


def test_cloudflare_warp_enabled_defaults(tmp_path: Path) -> None:
    _enable_warp_unit(tmp_path)

    mod = cloudflare_warp.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.rootDir is None
    assert mod.udpPort is None
    assert mod.resolve_claims() == {"cloudflare-warp", PortClaim("udp", 2408)}

    cfg = emit_config(mod, source="services.cloudflare-warp", prefix=mod.prefix)
    assert cfg.get(("services", "cloudflare-warp", "enable")).value is True


def test_cloudflare_warp_dropin_root_dir_and_mdm_port(tmp_path: Path) -> None:
    _enable_warp_unit(tmp_path)

    dropin_dir = tmp_path / "etc" / "systemd" / "system" / "warp-svc.service.d"
    dropin_dir.mkdir(parents=True)
    (dropin_dir / "override.conf").write_text(
        "[Service]\nWorkingDirectory=-/srv/cloudflare-warp\n",
        encoding="utf-8",
    )

    state_dir = tmp_path / "srv" / "cloudflare-warp"
    state_dir.mkdir(parents=True)
    (state_dir / "mdm.xml").write_text(
        """\
<dict>
  <key>organization</key>
  <string>acme</string>
  <key>override_warp_endpoint</key>
  <string>203.0.113.10:500</string>
</dict>
""",
        encoding="utf-8",
    )

    mod = cloudflare_warp.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.rootDir == "/srv/cloudflare-warp"
    assert mod.udpPort == 500
    assert mod.resolve_claims() == {"cloudflare-warp", PortClaim("udp", 500)}

    cfg = emit_config(mod, source="services.cloudflare-warp", prefix=mod.prefix)
    assert (
        cfg.get(("services", "cloudflare-warp", "rootDir")).value
        == "/srv/cloudflare-warp"
    )
    assert cfg.get(("services", "cloudflare-warp", "udpPort")).value == 500


def test_cloudflare_warp_mdm_single_config_and_ipv6(tmp_path: Path) -> None:
    _enable_warp_unit(tmp_path)

    state_dir = tmp_path / "var" / "lib" / "cloudflare-warp"
    state_dir.mkdir(parents=True)
    (state_dir / "mdm.xml").write_text(
        """\
<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0">
<dict>
  <key>configs</key>
  <array>
    <dict>
      <key>override_warp_endpoint</key>
      <string>[2001:db8::1]:4500</string>
    </dict>
  </array>
</dict>
</plist>
""",
        encoding="utf-8",
    )

    mod = cloudflare_warp.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.udpPort == 4500
    assert mod.resolve_claims() == {"cloudflare-warp", PortClaim("udp", 4500)}


def test_cloudflare_warp_assigns_default_port_unconditionally(tmp_path: Path) -> None:
    _enable_warp_unit(tmp_path)

    state_dir = tmp_path / "var" / "lib" / "cloudflare-warp"
    state_dir.mkdir(parents=True)
    (state_dir / "mdm.xml").write_text(
        """\
<dict>
  <key>override_warp_endpoint</key>
  <string>203.0.113.10:2408</string>
</dict>
""",
        encoding="utf-8",
    )

    mod = cloudflare_warp.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.udpPort == 2408
    assert mod.resolve_claims() == {"cloudflare-warp", PortClaim("udp", 2408)}


def test_cloudflare_warp_mdm_zero_port_and_multi_org_ignored(tmp_path: Path) -> None:
    _enable_warp_unit(tmp_path)

    state_dir = tmp_path / "var" / "lib" / "cloudflare-warp"
    state_dir.mkdir(parents=True)
    (state_dir / "mdm.xml").write_text(
        """\
<dict>
  <key>override_warp_endpoint</key>
  <string>203.0.113.10:0</string>
  <key>configs</key>
  <array>
    <dict>
      <key>override_warp_endpoint</key>
      <string>203.0.113.11:500</string>
    </dict>
    <dict>
      <key>override_warp_endpoint</key>
      <string>203.0.113.12:1701</string>
    </dict>
  </array>
</dict>
""",
        encoding="utf-8",
    )

    mod = cloudflare_warp.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.udpPort is None
    assert mod.resolve_claims() == {"cloudflare-warp", PortClaim("udp", 2408)}


def test_cloudflare_warp_ignores_runtime_settings_json(tmp_path: Path) -> None:
    _enable_warp_unit(tmp_path)

    state_dir = tmp_path / "var" / "lib" / "cloudflare-warp"
    state_dir.mkdir(parents=True)
    (state_dir / "settings.json").write_text(
        '{"override_warp_endpoint": "203.0.113.99:500"}\n',
        encoding="utf-8",
    )

    mod = cloudflare_warp.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.udpPort is None
    assert mod.resolve_claims() == {"cloudflare-warp", PortClaim("udp", 2408)}


@pytest.mark.nix_eval
def test_cloudflare_warp_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _enable_warp_unit(tmp_path)

    dropin_dir = tmp_path / "etc" / "systemd" / "system" / "warp-svc.service.d"
    dropin_dir.mkdir(parents=True)
    (dropin_dir / "override.conf").write_text(
        "[Service]\nWorkingDirectory=/srv/cloudflare-warp\n",
        encoding="utf-8",
    )

    state_dir = tmp_path / "srv" / "cloudflare-warp"
    state_dir.mkdir(parents=True)
    (state_dir / "mdm.xml").write_text(
        """\
<dict>
  <key>override_warp_endpoint</key>
  <string>203.0.113.10:500</string>
</dict>
""",
        encoding="utf-8",
    )

    mod = cloudflare_warp.scan(SystemContext(tmp_path))
    assert mod is not None
    cfg = emit_config(mod, source="services.cloudflare-warp", prefix=mod.prefix)
    # pkgs.cloudflare-warp is unfree; enable allowUnfree for toplevel evaluation.
    cfg.set_option(("nixpkgs", "config", "allowUnfree"), True, source="test")
    assert assert_nix_evaluates(cfg).ok
