from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.export.renderer import NixRenderer
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.scanners.services.fail2ban import fail2ban
from nix_scribe.tools.eval import NixEvalResult


def _enable_unit(root: Path, unit: str = "fail2ban.service") -> None:
    unit_dir = root / "usr" / "lib" / "systemd" / "system"
    wants_dir = root / "etc" / "systemd" / "system" / "multi-user.target.wants"
    unit_dir.mkdir(parents=True, exist_ok=True)
    wants_dir.mkdir(parents=True, exist_ok=True)
    unit_file = unit_dir / unit
    unit_file.write_text("[Unit]\nDescription=Fail2Ban Service\n", encoding="utf-8")
    (wants_dir / unit).symlink_to(f"/usr/lib/systemd/system/{unit}")


def _write_file(root: Path, rel_path: str, content: str) -> None:
    path = root / rel_path.lstrip("/")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def test_empty_root_returns_none(tmp_path: Path) -> None:
    assert fail2ban.scan(SystemContext(tmp_path)) is None


def test_disabled_unit_with_local_config_returns_none(tmp_path: Path) -> None:
    _write_file(
        tmp_path,
        "/etc/fail2ban/jail.local",
        "[DEFAULT]\nbantime = 2h\n",
    )
    assert fail2ban.scan(SystemContext(tmp_path)) is None


def test_enabled_service_skips_stock_files(tmp_path: Path) -> None:
    _enable_unit(tmp_path)
    _write_file(
        tmp_path,
        "/etc/fail2ban/jail.conf",
        "[DEFAULT]\nbantime = 99h\nmaxretry = 99\n[stock-jail]\nenabled = true\n",
    )
    _write_file(
        tmp_path,
        "/etc/fail2ban/fail2ban.conf",
        "[DEFAULT]\nloglevel = CRITICAL\n",
    )
    _write_file(
        tmp_path,
        "/etc/fail2ban/jail.d/defaults-debian.conf",
        "[DEFAULT]\nbanaction = nftables\nbanaction_allports = nftables[type=allports]\nbackend = systemd\n[sshd]\nenabled = true\n",
    )
    _write_file(
        tmp_path,
        "/etc/fail2ban/jail.d/00-firewalld.conf",
        "[DEFAULT]\nbanaction = firewallcmd-rich-rules\nbanaction_allports = firewallcmd-rich-rules\n",
    )
    _write_file(
        tmp_path,
        "/etc/fail2ban/jail.d/00-systemd.conf",
        "[DEFAULT]\nbackend = systemd\n",
    )

    mod = fail2ban.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.bantime is None
    assert mod.maxretry is None
    assert mod.banaction is None
    assert mod.banaction_allports is None
    assert not mod.jails
    assert not mod.daemonSettings
    assert mod.resolve_claims() == {"fail2ban"}


def test_precedence_order_and_option_mapping(tmp_path: Path) -> None:
    _enable_unit(tmp_path)
    _write_file(
        tmp_path,
        "/etc/fail2ban/jail.d/10-base.conf",
        """\
[INCLUDES]
before = paths-debian.conf

[DEFAULT]
bantime = 30m
maxretry = 5
ignoreip = 10.0.0.0/8, 192.168.1.10
banaction = iptables-multiport
banaction_allports = iptables-allports
backend = systemd
findtime = 15m

[sshd]
enabled = true
port = 22
""",
    )
    _write_file(
        tmp_path,
        "/etc/fail2ban/jail.local",
        """\
[DEFAULT]
bantime = 1h
bantime.increment = true
bantime.factor = 2
bantime.maxtime = 48h
bantime.multipliers = 1 2 4 8
bantime.overalljails = true
bantime.rndtime = 8m

[sshd]
port = 2222
maxretry = 3

[nginx-http-auth]
enabled = true
filter = nginx-http-auth
logpath = /var/log/nginx/error.log
""",
    )
    _write_file(
        tmp_path,
        "/etc/fail2ban/jail.d/99-override.local",
        """\
[DEFAULT]
maxretry = 4
ignoreip = 10.10.0.0/16
    2001:db8::/32

[sshd]
enabled = false
""",
    )
    _write_file(
        tmp_path,
        "/etc/fail2ban/fail2ban.d/10-base.conf",
        """\
[INCLUDES]
before = fail2ban.conf

[Definition]
loglevel = NOTICE
dbpurgeage = 2d
""",
    )
    _write_file(
        tmp_path,
        "/etc/fail2ban/fail2ban.local",
        """\
[Definition]
loglevel = DEBUG
dbmaxmatches = 20
""",
    )
    _write_file(
        tmp_path,
        "/etc/fail2ban/fail2ban.d/99-local.local",
        """\
[Definition]
logtarget = STDERR
""",
    )

    mod = fail2ban.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.bantime == "1h"
    assert mod.maxretry == 4
    assert mod.ignoreIP == ["10.10.0.0/16", "2001:db8::/32"]
    assert mod.banaction == "iptables-multiport"
    assert mod.banaction_allports == "iptables-allports"

    inc = mod.bantime_increment
    assert inc is not None
    assert inc.enable is True
    assert inc.factor == "2"
    assert inc.maxtime == "48h"
    assert inc.multipliers == "1 2 4 8"
    assert inc.overalljails is True
    assert inc.rndtime == "8m"
    assert inc.formula is None

    assert mod.jails == {
        "DEFAULT": {"settings": {"findtime": "15m"}},
        "sshd": {"enabled": False, "settings": {"port": 2222, "maxretry": 3}},
        "nginx-http-auth": {
            "enabled": True,
            "settings": {
                "filter": "nginx-http-auth",
                "logpath": "/var/log/nginx/error.log",
            },
        },
    }
    assert mod.daemonSettings == {
        "Definition": {
            "loglevel": "DEBUG",
            "dbpurgeage": "2d",
            "dbmaxmatches": 20,
            "logtarget": "STDERR",
        }
    }

    cfg = emit_config(mod, source="services.fail2ban", prefix=mod.prefix)
    assert cfg.get(("services", "fail2ban", "banaction-allports")).value == (
        "iptables-allports"
    )
    assert cfg.get(("services", "fail2ban", "bantime-increment", "factor")).value == "2"


def test_formula_and_multipliers_conflict_prefers_multipliers(tmp_path: Path) -> None:
    _enable_unit(tmp_path)
    _write_file(
        tmp_path,
        "/etc/fail2ban/jail.local",
        """\
[DEFAULT]
bantime.increment = true
bantime.formula = ban.Time * (1<<(ban.Count if ban.Count<20 else 20)) * banFactor
bantime.multipliers = 1 2 4 8
""",
    )
    mod = fail2ban.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.bantime_increment.multipliers == "1 2 4 8"
    assert mod.bantime_increment.formula is None


def test_socket_unit_enables_module(tmp_path: Path) -> None:
    _enable_unit(tmp_path, unit="fail2ban.socket")
    _write_file(
        tmp_path,
        "/etc/fail2ban/jail.local",
        "[DEFAULT]\nbantime = 3600\n",
    )
    mod = fail2ban.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.bantime == "3600"


def test_jail_without_enabled_preserves_settings_only(tmp_path: Path) -> None:
    _enable_unit(tmp_path)
    _write_file(
        tmp_path,
        "/etc/fail2ban/jail.local",
        """\
[sshd]
port = 2200
""",
    )
    mod = fail2ban.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.jails == {"sshd": {"settings": {"port": 2200}}}


def test_multiline_continuations_reindented_in_rendered_config(
    tmp_path: Path,
) -> None:
    _enable_unit(tmp_path)
    _write_file(
        tmp_path,
        "/etc/fail2ban/jail.local",
        """\
[nginx-http-auth]
enabled = true
logpath = /var/log/nginx/error.log
    /var/log/nginx/vhosts.error.log
action = %(action_mwl)s
    %(action_abuseipdb)s
""",
    )
    _write_file(
        tmp_path,
        "/etc/fail2ban/fail2ban.local",
        """\
[Thread]
stacksize = 0
""",
    )

    mod = fail2ban.scan(SystemContext(tmp_path))
    assert mod is not None
    cfg = emit_config(mod, source="services.fail2ban", prefix=mod.prefix)
    assert (
        cfg.get(
            ("services", "fail2ban", "jails", "nginx-http-auth", "settings", "logpath")
        ).value
        == "/var/log/nginx/error.log\n  /var/log/nginx/vhosts.error.log"
    )
    assert (
        cfg.get(
            ("services", "fail2ban", "jails", "nginx-http-auth", "settings", "action")
        ).value
        == "%(action_mwl)s\n  %(action_abuseipdb)s"
    )
    rendered = NixRenderer().render_configuration(cfg)
    assert (
        "        logpath = ''\n"
        "          /var/log/nginx/error.log\n"
        "            /var/log/nginx/vhosts.error.log'';"
    ) in rendered
    assert (
        "        action = ''\n"
        "          %(action_mwl)s\n"
        "            %(action_abuseipdb)s'';"
    ) in rendered
    assert mod.daemonSettings == {"Thread": {"stacksize": 0}}


def test_mixed_case_keys_and_cross_file_overrides(tmp_path: Path) -> None:
    _enable_unit(tmp_path)
    _write_file(
        tmp_path,
        "/etc/fail2ban/jail.d/10-base.conf",
        """\
[DEFAULT]
bantime = 15m
bantime.increment = true
BanTime = 30m
ignoreIP = 10.0.0.0/8

[sshd]
Enabled = true
""",
    )
    _write_file(
        tmp_path,
        "/etc/fail2ban/jail.local",
        """\
[DEFAULT]
bantime = 1h
Bantime.Increment = false

[sshd]
Enabled = false
""",
    )

    mod = fail2ban.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.bantime == "1h"
    assert mod.ignoreIP == ["10.0.0.0/8"]
    assert mod.bantime_increment is not None
    assert mod.bantime_increment.enable is False
    assert mod.jails == {"sshd": {"enabled": False}}


def test_warns_on_non_systemd_backend_and_skips_empty_socket(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    _enable_unit(tmp_path)
    _write_file(
        tmp_path,
        "/etc/fail2ban/jail.local",
        "[DEFAULT]\nbackend = pyinotify\n",
    )
    _write_file(
        tmp_path,
        "/etc/fail2ban/fail2ban.local",
        "[Definition]\nsocket =\nloglevel = INFO\n",
    )

    with caplog.at_level("WARNING"):
        mod = fail2ban.scan(SystemContext(tmp_path))

    assert mod is not None
    assert not mod.jails
    assert mod.daemonSettings == {"Definition": {"loglevel": "INFO"}}
    assert any("pyinotify" in rec.message for rec in caplog.records)
    assert any("Definition.socket" in rec.message for rec in caplog.records)


@pytest.mark.nix_eval
def test_fail2ban_multiline_interpolation_and_daemon_sections_eval(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _enable_unit(tmp_path)
    _write_file(
        tmp_path,
        "/etc/fail2ban/jail.d/20-custom.conf",
        """\
[apache-auth]
enabled = true
filter = apache-auth
action = iptables-multiport[name=HTTP, port="http,https"]
logpath = %(apache_error_log)s
    /var/log/httpd/ssl_error_log
""",
    )
    _write_file(
        tmp_path,
        "/etc/fail2ban/fail2ban.local",
        """\
[Thread]
stacksize = 0
""",
    )

    mod = fail2ban.scan(SystemContext(tmp_path))
    assert mod is not None
    result = assert_nix_evaluates(mod)
    assert result.ok, result.stderr


@pytest.mark.nix_eval
def test_fail2ban_full_config_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _enable_unit(tmp_path)
    _write_file(
        tmp_path,
        "/etc/fail2ban/jail.d/10-base.conf",
        """\
[DEFAULT]
bantime = 30m
maxretry = 5
ignoreip = 10.0.0.0/8 192.168.1.0/24
banaction = nftables-multiport
banaction_allports = nftables-allports
backend = systemd
findtime = 10m
""",
    )
    _write_file(
        tmp_path,
        "/etc/fail2ban/jail.local",
        """\
[DEFAULT]
bantime = 1h
bantime.increment = true
bantime.factor = 4
bantime.maxtime = 48h
bantime.multipliers = 1 2 4 8 16
bantime.overalljails = true
bantime.rndtime = 8m

[sshd]
enabled = true
port = 2222
maxretry = 3

[nginx-http-auth]
enabled = true
filter = nginx-http-auth
port = http,https
logpath = /var/log/nginx/error.log
""",
    )
    _write_file(
        tmp_path,
        "/etc/fail2ban/fail2ban.local",
        """\
[Definition]
loglevel = DEBUG
dbpurgeage = 2d
dbmaxmatches = 20
""",
    )

    mod = fail2ban.scan(SystemContext(tmp_path))
    assert mod is not None
    result = assert_nix_evaluates(mod)
    assert result.ok, result.stderr


@pytest.mark.nix_eval
def test_fail2ban_formula_and_conflict_evaluate_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _enable_unit(tmp_path)
    _write_file(
        tmp_path,
        "/etc/fail2ban/jail.local",
        """\
[DEFAULT]
bantime = 3600
bantime.increment = yes
bantime.formula = ban.Time * math.exp(float(ban.Count+1)*banFactor)/math.exp(1*banFactor)

[sshd]
enabled = false
""",
    )
    mod = fail2ban.scan(SystemContext(tmp_path))
    assert mod is not None
    result = assert_nix_evaluates(mod)
    assert result.ok, result.stderr

    # Adding multipliers triggers conflict resolution so NixOS assertion stays satisfied.
    _write_file(
        tmp_path,
        "/etc/fail2ban/jail.d/99-override.local",
        "[DEFAULT]\nbantime.multipliers = 1 2 4 8\n",
    )
    mod_conflict = fail2ban.scan(SystemContext(tmp_path))
    assert mod_conflict is not None
    result_conflict = assert_nix_evaluates(mod_conflict)
    assert result_conflict.ok, result_conflict.stderr
