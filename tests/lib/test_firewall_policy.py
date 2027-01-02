from pathlib import Path
from types import MappingProxyType
from unittest.mock import patch

import pytest

from nix_scribe.lib.claims import PortClaim
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.diagnostics import Diagnostics, Severity
from nix_scribe.lib.firewall import HostFirewallPolicy, apply_open_firewall
from nix_scribe.lib.nix_module import NixModule, option
from nix_scribe.lib.scanner import presence_scanner


class _SampleService(NixModule, prefix="services.sample", claims={"sample"}):
    enable: bool = option(nix_default=False)
    openFirewall: bool = option(nix_default=True)


class _NoOpenFirewall(NixModule, prefix="services.nofw"):
    enable: bool = option(nix_default=False)


def _install_unit(root: Path, unit: str, *, enabled: bool = True) -> None:
    unit_dir = root / "usr" / "lib" / "systemd" / "system"
    unit_dir.mkdir(parents=True, exist_ok=True)
    (unit_dir / unit).write_text(f"[Unit]\nDescription={unit}\n", encoding="utf-8")
    if enabled:
        wants_dir = root / "etc" / "systemd" / "system" / "multi-user.target.wants"
        wants_dir.mkdir(parents=True, exist_ok=True)
        (wants_dir / unit).symlink_to(f"/usr/lib/systemd/system/{unit}")


def _write_file(root: Path, guest_path: str, content: str) -> Path:
    target = root / guest_path.lstrip("/")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return target


def test_allows_globally_interval_union_and_boundaries() -> None:
    policy = HostFirewallPolicy(
        backend="ufw",
        active=True,
        ports=MappingProxyType(
            {
                None: MappingProxyType(
                    {
                        "tcp": (
                            (22, 22),
                            (1714, 1740),
                            (1741, 1764),
                            (5000, 5020),
                            (5010, 5030),
                        ),
                        "udp": ((1025, 65535),),
                    }
                ),
                "wg0": MappingProxyType({"tcp": ((2222, 2222),)}),
            }
        ),
        implicit_global_ports=MappingProxyType({"udp": ((5353, 5353),)}),
    )

    assert policy.allows_globally("tcp", 22)
    assert policy.allows_globally("tcp", 1714, 1764)
    assert policy.allows_globally("tcp", 5000, 5030)
    assert not policy.allows_globally("tcp", 1714, 1765)
    assert not policy.allows_globally("tcp", 2222)
    assert policy.allows_globally("udp", 53317)
    assert policy.allows_globally("udp", 5353)
    assert not policy.allows_globally("tcp", 5353)
    assert not policy.allows_globally("tcp", 100, 50)


def test_allows_globally_gap_is_rejected_and_inactive_allows_all() -> None:
    gapped = HostFirewallPolicy(
        backend="ufw",
        active=True,
        ports=MappingProxyType(
            {None: MappingProxyType({"tcp": ((1714, 1739), (1741, 1764))})}
        ),
    )
    assert not gapped.allows_globally("tcp", 1714, 1764)
    assert gapped.allows_globally("tcp", 1714, 1739)

    inactive = HostFirewallPolicy(backend="none", active=False)
    assert inactive.allows_globally("tcp", 22)
    assert inactive.allows_globally("udp", 1714, 1764)


def test_context_firewall_caches_isolates_denials_and_uses_sudo(
    tmp_path: Path,
) -> None:
    _install_unit(tmp_path, "ufw.service")
    _write_file(tmp_path, "/etc/ufw/ufw.conf", "ENABLED=yes\n")
    _write_file(tmp_path, "/etc/default/ufw", 'DEFAULT_INPUT_POLICY="DROP"\n')
    rules_file = _write_file(
        tmp_path,
        "/etc/ufw/user.rules",
        "*filter\n-A ufw-user-input -p tcp --dport 22 -j ACCEPT\nCOMMIT\n",
    )

    outer_denied: list[str] = []
    ctx = SystemContext(
        tmp_path, use_sudo=False, on_permission_denied=outer_denied.append
    )
    real_read_text = Path.read_text

    def deny_user_rules(self: Path, *args, **kwargs):
        if self == rules_file:
            raise PermissionError("denied")
        return real_read_text(self, *args, **kwargs)

    with patch.object(Path, "read_text", deny_user_rules):
        first = ctx.firewall
        second = ctx.firewall

    assert first is second
    assert first.active is True
    assert first.permission_denied is True
    assert first.denied_paths == ("/etc/ufw/user.rules",)
    # Strict reads inside firewall policy do not leak into outer on_permission_denied.
    assert outer_denied == []

    # With upfront use_sudo=True, context.strict reads restricted rules via sudo.
    sudo_ctx = SystemContext(tmp_path, use_sudo=True)
    with (
        patch(
            "subprocess.run",
            return_value=type("R", (), {"stdout": rules_file.read_text()})(),
        ),
        patch.object(Path, "read_text", deny_user_rules),
    ):
        elevated = sudo_ctx.firewall
        assert elevated.permission_denied is False
        assert elevated.allows_globally("tcp", 22) is True


def test_firewalld_unreadable_etc_does_not_trust_usr_lib_accept(tmp_path: Path) -> None:
    _install_unit(tmp_path, "firewalld.service")
    _write_file(tmp_path, "/etc/firewalld/firewalld.conf", "DefaultZone=trusted\n")
    _write_file(
        tmp_path,
        "/usr/lib/firewalld/zones/trusted.xml",
        '<zone target="ACCEPT"/>\n',
    )
    etc_zone = _write_file(
        tmp_path,
        "/etc/firewalld/zones/trusted.xml",
        "<zone/>\n",
    )

    real_read_text = Path.read_text

    def deny_etc_zone(self: Path, *args, **kwargs):
        if self == etc_zone:
            raise PermissionError("denied")
        return real_read_text(self, *args, **kwargs)

    ctx = SystemContext(tmp_path, use_sudo=False)
    with patch.object(Path, "read_text", deny_etc_zone):
        policy = ctx.firewall

    assert policy.backend == "firewalld"
    assert policy.active is True
    assert policy.permission_denied is True
    assert "/etc/firewalld/zones/trusted.xml" in policy.denied_paths


def test_ufw_before6_rules_multicast_mdns_allows_udp_5353(tmp_path: Path) -> None:
    _install_unit(tmp_path, "ufw.service")
    _write_file(tmp_path, "/etc/ufw/ufw.conf", "ENABLED=yes\n")
    _write_file(tmp_path, "/etc/default/ufw", 'DEFAULT_INPUT_POLICY="DROP"\n')
    _write_file(
        tmp_path,
        "/etc/ufw/before6.rules",
        "*filter\n-A ufw6-before-input -p udp -d ff02::fb --dport 5353 -j ACCEPT\nCOMMIT\n",
    )

    policy = SystemContext(tmp_path).firewall
    assert policy.active is True
    assert policy.allows_globally("udp", 5353) is True
    assert policy.ports == {}


def test_apply_open_firewall_validates_attr_and_handles_all_policy_states(
    tmp_path: Path,
) -> None:
    ctx = SystemContext(tmp_path)
    with pytest.raises(ValueError, match="has no declared option field 'openFirewal'"):
        apply_open_firewall(
            _SampleService(enable=True),
            ctx,
            (PortClaim("tcp", 22),),
            attr="openFirewal",
        )
    with pytest.raises(ValueError, match="has no declared option field 'openFirewall'"):
        apply_open_firewall(
            _NoOpenFirewall(enable=True),
            ctx,
            (PortClaim("tcp", 22),),
        )

    # Inactive firewall: leave default True and claim ports.
    mod_inactive = _SampleService(enable=True)
    apply_open_firewall(mod_inactive, ctx, (PortClaim("tcp", 22),))
    assert mod_inactive.openFirewall is None
    assert mod_inactive.resolve_claims() == {"sample", PortClaim("tcp", 22)}

    # Active restrictive firewall: set openFirewall = False and claim nothing.
    _install_unit(tmp_path, "nftables.service")
    restrictive_ctx = SystemContext(tmp_path)
    mod_restricted = _SampleService(enable=True)
    apply_open_firewall(mod_restricted, restrictive_ctx, (PortClaim("tcp", 22),))
    assert mod_restricted.openFirewall is False
    assert mod_restricted.resolve_claims() == {"sample"}

    # Permission-denied firewall: keep default True, emit single warning, claim ports.
    denied_ctx = SystemContext(tmp_path)
    denied_ctx.__dict__["firewall"] = HostFirewallPolicy(
        backend="ufw",
        active=True,
        permission_denied=True,
        denied_paths=("/etc/ufw/user.rules", "/etc/ufw/user6.rules"),
    )
    diags = Diagnostics()
    mod_denied = _SampleService(enable=True)
    apply_open_firewall(
        mod_denied,
        denied_ctx,
        (PortClaim("tcp", 22), PortClaim("tcp", 2222)),
        diagnostics=diags,
    )
    assert mod_denied.openFirewall is None
    assert mod_denied.resolve_claims() == {
        "sample",
        PortClaim("tcp", 22),
        PortClaim("tcp", 2222),
    }
    assert len(diags.warnings) == 1
    assert diags.warnings[0].severity == Severity.WARNING
    assert diags.warnings[0].code == "firewall.permission_denied"
    assert "/etc/ufw/user.rules" in diags.warnings[0].message


def test_presence_scanner_open_firewall_ports(tmp_path: Path) -> None:
    bin_dir = tmp_path / "usr" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "sample-bin").touch()

    scanner = presence_scanner(
        "services.sample",
        _SampleService,
        binaries=("sample-bin",),
        open_firewall_ports=(PortClaim("tcp", 53317), PortClaim("udp", 53317)),
    )

    open_mod = scanner.scan(SystemContext(tmp_path))
    assert open_mod is not None
    assert open_mod.openFirewall is None
    assert open_mod.resolve_claims() == {
        "sample",
        PortClaim("tcp", 53317),
        PortClaim("udp", 53317),
    }

    _install_unit(tmp_path, "nftables.service")
    restricted_mod = scanner.scan(SystemContext(tmp_path))
    assert restricted_mod is not None
    assert restricted_mod.openFirewall is False
    assert restricted_mod.resolve_claims() == {"sample"}

    # Fails fast at construction time on an invalid open_firewall_attr.
    with pytest.raises(ValueError, match="has no declared option field 'openFirewal'"):
        presence_scanner(
            "services.bad",
            _SampleService,
            binaries=("sample-bin",),
            open_firewall_ports=(PortClaim("tcp", 53317),),
            open_firewall_attr="openFirewal",
        )

    # Forwards diagnostics when firewall rules are unreadable.
    denied_ctx = SystemContext(tmp_path)
    denied_ctx.__dict__["firewall"] = HostFirewallPolicy(
        backend="ufw",
        active=True,
        permission_denied=True,
        denied_paths=("/etc/ufw/user.rules",),
    )
    diags = Diagnostics()
    denied_mod = scanner.scan(denied_ctx, diags)
    assert denied_mod is not None
    assert denied_mod.openFirewall is None
    assert len(diags.warnings) == 1
    assert diags.warnings[0].code == "firewall.permission_denied"


def test_apply_open_firewall_empty_ports_and_frozen_module(tmp_path: Path) -> None:
    ctx = SystemContext(tmp_path)
    mod = _SampleService(enable=True)
    apply_open_firewall(mod, ctx, ())
    assert mod.openFirewall is None
    assert mod.resolve_claims() == {"sample"}

    # Frozen module raises before emitting any permission-denied warning.
    denied_ctx = SystemContext(tmp_path)
    denied_ctx.__dict__["firewall"] = HostFirewallPolicy(
        backend="ufw",
        active=True,
        permission_denied=True,
        denied_paths=("/etc/ufw/user.rules",),
    )
    frozen = _SampleService(enable=True).freeze()
    diags = Diagnostics()
    with pytest.raises(AttributeError):
        apply_open_firewall(
            frozen, denied_ctx, (PortClaim("tcp", 22),), diagnostics=diags
        )
    assert diags.warnings == ()


def test_restricted_firewalld_directory_via_lstat_denial(tmp_path: Path) -> None:
    _install_unit(tmp_path, "firewalld.service")
    _write_file(tmp_path, "/etc/firewalld/firewalld.conf", "DefaultZone=trusted\n")
    _write_file(
        tmp_path,
        "/usr/lib/firewalld/zones/trusted.xml",
        '<zone target="ACCEPT"/>\n',
    )
    etc_zones = tmp_path / "etc" / "firewalld" / "zones"
    etc_zones.mkdir(parents=True, exist_ok=True)
    etc_trusted = etc_zones / "trusted.xml"
    etc_trusted.write_text("<zone/>\n", encoding="utf-8")

    real_lstat = Path.lstat
    real_stat = Path.stat

    def deny_zones_lstat(self: Path):
        if self == etc_trusted:
            raise PermissionError("denied")
        return real_lstat(self)

    def deny_zones_stat(self: Path, *args, **kwargs):
        if self == etc_trusted:
            raise PermissionError("denied")
        return real_stat(self, *args, **kwargs)

    ctx = SystemContext(tmp_path, use_sudo=False)
    with (
        patch.object(Path, "lstat", deny_zones_lstat),
        patch.object(Path, "stat", deny_zones_stat),
    ):
        policy = ctx.firewall

    assert policy.backend == "firewalld"
    assert policy.active is True
    assert policy.permission_denied is True
    assert "/etc/firewalld/zones/trusted.xml" in policy.denied_paths


def test_systemctl_denial_does_not_taint_firewall_policy(tmp_path: Path) -> None:
    _install_unit(tmp_path, "ufw.service")
    _write_file(tmp_path, "/etc/ufw/ufw.conf", "ENABLED=no\n")
    secret_wants = tmp_path / "etc" / "systemd" / "system" / "unrelated.target.wants"
    secret_wants.mkdir(parents=True, exist_ok=True)

    real_listdir = __import__("os").listdir

    def deny_unrelated(path):
        if Path(path) == secret_wants:
            raise PermissionError("denied")
        return real_listdir(path)

    outer_denied: list[str] = []
    ctx = SystemContext(
        tmp_path, use_sudo=False, on_permission_denied=outer_denied.append
    )
    with patch("os.listdir", side_effect=deny_unrelated):
        policy = ctx.firewall

    assert policy.backend == "none"
    assert policy.active is False
    assert policy.explicitly_disabled is True
    assert policy.permission_denied is False
    assert policy.denied_paths == ()
    assert outer_denied == []
    assert "/etc/systemd/system/unrelated.target.wants" in ctx.shared_denied_paths


def test_ufw_before_rules_mdns_drop_overrides_before6_accept(tmp_path: Path) -> None:
    _install_unit(tmp_path, "ufw.service")
    _write_file(tmp_path, "/etc/ufw/ufw.conf", "ENABLED=yes\n")
    _write_file(tmp_path, "/etc/default/ufw", 'DEFAULT_INPUT_POLICY="DROP"\n')
    _write_file(
        tmp_path,
        "/etc/ufw/before.rules",
        "*filter\n-A ufw-before-input -p udp -d 224.0.0.251 --dport 5353 -j DROP\nCOMMIT\n",
    )
    _write_file(
        tmp_path,
        "/etc/ufw/before6.rules",
        "*filter\n-A ufw6-before-input -p udp -d ff02::fb --dport 5353 -j ACCEPT\nCOMMIT\n",
    )

    policy = SystemContext(tmp_path).firewall
    assert policy.active is True
    assert policy.allows_globally("udp", 5353) is False


def test_ufw_unrestricted_non_port_allow_rule_emits_warning(tmp_path: Path) -> None:
    _install_unit(tmp_path, "ufw.service")
    _write_file(tmp_path, "/etc/ufw/ufw.conf", "ENABLED=yes\n")
    _write_file(tmp_path, "/etc/default/ufw", 'DEFAULT_INPUT_POLICY="DROP"\n')
    _write_file(
        tmp_path,
        "/etc/ufw/user.rules",
        """\
*filter
-A ufw-user-input -p tcp -j ACCEPT
-A ufw-user-input -p gre -j ACCEPT
COMMIT
""",
    )

    policy = SystemContext(tmp_path).firewall
    assert len(policy.warnings) == 2
    assert all(w.code == "firewall.skipped_rule" for w in policy.warnings)


def test_unbound_firewalld_zone_rich_rule_does_not_warn(tmp_path: Path) -> None:
    _install_unit(tmp_path, "firewalld.service")
    _write_file(tmp_path, "/etc/firewalld/firewalld.conf", "DefaultZone=public\n")
    _write_file(tmp_path, "/etc/firewalld/zones/public.xml", "<zone/>\n")
    _write_file(
        tmp_path,
        "/etc/firewalld/zones/unused.xml",
        '<zone><rule family="ipv4"><service name="ssh"/><accept/></rule></zone>\n',
    )

    policy = SystemContext(tmp_path).firewall
    assert policy.warnings == ()


def test_ufw_explicit_deny_and_reject_rules_warn_and_block_later_accepts(
    tmp_path: Path,
) -> None:
    _install_unit(tmp_path, "ufw.service")
    _write_file(tmp_path, "/etc/ufw/ufw.conf", "ENABLED=yes\n")
    _write_file(tmp_path, "/etc/default/ufw", 'DEFAULT_INPUT_POLICY="DROP"\n')
    _write_file(
        tmp_path,
        "/etc/ufw/user.rules",
        """\
*filter
-A ufw-user-input -p tcp --dport 22 -j DROP
-A ufw-user-input -p tcp --dport 1:1024 -j ACCEPT
-A ufw-user-input -p tcp --dport 8080 -s 203.0.113.5 -j REJECT
-A ufw-user-input -p tcp --dport 8080 -j ACCEPT
-A ufw-user-input -p tcp --dport 9090 -j ACCEPT
-A ufw-user-input -p tcp --dport 9090 -j DROP
COMMIT
""",
    )

    policy = SystemContext(tmp_path).firewall
    assert policy.allows_globally("tcp", 22) is False
    assert policy.allows_globally("tcp", 80) is True
    assert policy.allows_globally("tcp", 8080) is True
    # Earlier ACCEPT wins over later DROP in iptables first-match order.
    assert policy.allows_globally("tcp", 9090) is True
    assert policy.ports[None]["tcp"] == (
        (1, 21),
        (23, 1024),
        (8080, 8080),
        (9090, 9090),
    )

    skipped = [w for w in policy.warnings if w.code == "firewall.skipped_rule"]
    assert len(skipped) == 3
    assert any("drop rule tcp/22" in w.message for w in skipped)
    assert any("reject rule tcp/8080 (from 203.0.113.5)" in w.message for w in skipped)


def test_ufw_ipv6_disabled_skips_user6_and_before6_rules(tmp_path: Path) -> None:
    _install_unit(tmp_path, "ufw.service")
    _write_file(tmp_path, "/etc/ufw/ufw.conf", "ENABLED=yes\n")
    _write_file(
        tmp_path,
        "/etc/default/ufw",
        'DEFAULT_INPUT_POLICY="DROP"\nIPV6=no\n',
    )
    _write_file(
        tmp_path,
        "/etc/ufw/user.rules",
        "*filter\n-A ufw-user-input -p tcp --dport 80 -j ACCEPT\nCOMMIT\n",
    )
    _write_file(
        tmp_path,
        "/etc/ufw/user6.rules",
        "*filter\n-A ufw6-user-input -p tcp --dport 22 -j ACCEPT\nCOMMIT\n",
    )
    _write_file(
        tmp_path,
        "/etc/ufw/before.rules",
        "*filter\n-A ufw-before-input -p udp -d 224.0.0.251 --dport 5353 -j ACCEPT\nCOMMIT\n",
    )
    _write_file(
        tmp_path,
        "/etc/ufw/before6.rules",
        "*filter\n-A ufw6-before-input -i lo -j ACCEPT\nCOMMIT\n",
    )

    policy = SystemContext(tmp_path).firewall
    assert policy.allows_globally("tcp", 80) is True
    assert policy.allows_globally("tcp", 22) is False
    assert policy.allows_globally("udp", 5353) is True


def test_ufw_before_rules_mdns_respects_sport_module_and_any_destination(
    tmp_path: Path,
) -> None:
    _install_unit(tmp_path, "ufw.service")
    _write_file(tmp_path, "/etc/ufw/ufw.conf", "ENABLED=yes\n")
    _write_file(tmp_path, "/etc/default/ufw", 'DEFAULT_INPUT_POLICY="DROP"\n')
    _write_file(
        tmp_path,
        "/etc/ufw/before.rules",
        "*filter\n-A ufw-before-input -p udp -d 224.0.0.251 --sport 5353 --dport 5353 -j ACCEPT\nCOMMIT\n",
    )
    assert SystemContext(tmp_path).firewall.allows_globally("udp", 5353) is False

    _write_file(
        tmp_path,
        "/etc/ufw/before.rules",
        "*filter\n-A ufw-before-input -p udp --dport 5353 -j ACCEPT\nCOMMIT\n",
    )
    assert SystemContext(tmp_path).firewall.allows_globally("udp", 5353) is True


def test_first_existing_path_does_not_probe_path_exists_after_symlink_denial(
    tmp_path: Path,
) -> None:
    _install_unit(tmp_path, "ufw.service")
    _write_file(tmp_path, "/etc/ufw/ufw.conf", "ENABLED=yes\n")
    _write_file(tmp_path, "/etc/default/ufw", 'DEFAULT_INPUT_POLICY="DROP"\n')
    rules_path = _write_file(tmp_path, "/etc/ufw/user.rules", "*filter\nCOMMIT\n")

    lstat_calls = 0
    stat_calls = 0
    real_lstat = Path.lstat
    real_stat = Path.stat

    def deny_lstat(self: Path):
        nonlocal lstat_calls
        if self == rules_path:
            lstat_calls += 1
            raise PermissionError("denied")
        return real_lstat(self)

    def count_stat(self: Path, *args, **kwargs):
        nonlocal stat_calls
        if self == rules_path:
            stat_calls += 1
            raise PermissionError("denied")
        return real_stat(self, *args, **kwargs)

    ctx = SystemContext(tmp_path, use_sudo=False)
    with (
        patch.object(Path, "lstat", deny_lstat),
        patch.object(Path, "stat", count_stat),
    ):
        policy = ctx.firewall

    assert policy.permission_denied is True
    assert lstat_calls >= 1
    # path_exists (stat) is not probed after is_symlink (lstat) already denied.
    assert stat_calls == 0


def test_firewalld_trusted_default_warns_on_bound_restrictive_zone(
    tmp_path: Path,
) -> None:
    _install_unit(tmp_path, "firewalld.service")
    _write_file(tmp_path, "/etc/firewalld/firewalld.conf", "DefaultZone=trusted\n")
    _write_file(
        tmp_path,
        "/usr/lib/firewalld/zones/trusted.xml",
        '<zone target="ACCEPT"/>\n',
    )
    _write_file(
        tmp_path,
        "/etc/firewalld/zones/drop.xml",
        '<zone target="DROP"><interface name="eth0"/></zone>\n',
    )

    policy = SystemContext(tmp_path).firewall
    assert policy.active is False
    assert policy.explicitly_disabled is True
    assert len(policy.warnings) == 1
    assert "drop" in policy.warnings[0].message
