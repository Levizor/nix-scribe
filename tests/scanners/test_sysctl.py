from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.export.renderer import NixRenderer
from nix_scribe.lib.claims import ClaimRegistry
from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.registry import ScannerPhase
from nix_scribe.modules.nixos.boot.sysctl import SysctlClaim
from nix_scribe.nixscribe import NixScribe
from nix_scribe.scanners.boot.sysctl import sysctl
from nix_scribe.scanners.networking.networking import networking
from nix_scribe.tools.eval import NixEvalResult

MOCK_SYSCTL_CONF = """\
# /etc/sysctl.conf
vm.swappiness = 60
net.ipv4.ip_forward = 1
net.ipv6.conf.all.disable_ipv6 = 1
net.core.rmem_max = 16777216
"""

MOCK_SYSCTL_DROPIN_10 = """\
vm.swappiness = 10
-net/ipv4/tcp_congestion_control = bbr
net.ipv4.tcp_rmem = 4096 87380 6291456
kernel.sched_rt_runtime_us = -1
"""

MOCK_SYSCTL_DROPIN_99 = """\
net.ipv6.conf.default.disable_ipv6 = 1
vm.dirty_ratio = 15
"""


def test_sysctl_scanner_empty(tmp_path: Path) -> None:
    context = SystemContext(tmp_path)
    assert sysctl.scan(context) is None


def test_sysctl_scanner_only_ipv6_disable_claimed_returns_none(tmp_path: Path) -> None:
    etc_dir = tmp_path / "etc"
    etc_dir.mkdir(parents=True)
    (etc_dir / "sysctl.conf").write_text(
        "net.ipv6.conf.all.disable_ipv6 = 1\nnet.ipv6.conf.default.disable_ipv6 = 1\n",
        encoding="utf-8",
    )

    assert sysctl.phase == ScannerPhase.LATE
    claims = ClaimRegistry()
    claims.add(
        SysctlClaim("net.ipv6.conf.all.disable_ipv6"),
        SysctlClaim("net.ipv6.conf.default.disable_ipv6"),
        by="networking",
    )
    assert sysctl.scan(SystemContext(tmp_path), claims) is None


def test_sysctl_scanner_keeps_ipv6_disable_when_unclaimed(tmp_path: Path) -> None:
    etc_dir = tmp_path / "etc"
    etc_dir.mkdir(parents=True)
    (etc_dir / "sysctl.conf").write_text(
        "net.ipv6.conf.all.disable_ipv6 = 1\n",
        encoding="utf-8",
    )

    mod = sysctl.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.sysctl == {"net.ipv6.conf.all.disable_ipv6": 1}


def test_sysctl_integrates_with_networking_ipv6_claim(tmp_path: Path) -> None:
    etc_dir = tmp_path / "etc"
    etc_dir.mkdir(parents=True)
    (etc_dir / "sysctl.conf").write_text(
        "net.ipv6.conf.all.disable_ipv6 = 1\nvm.swappiness = 10\n",
        encoding="utf-8",
    )

    scribe = NixScribe(
        scanners={"networking": networking, "boot.sysctl": sysctl},
        root_path=tmp_path,
    )
    cfg = scribe.scan()
    assert cfg.get(("networking", "enableIPv6")).value is False
    assert (
        cfg.get(("boot", "kernel", "sysctl", "net.ipv6.conf.all.disable_ipv6")) is None
    )
    assert cfg.get(("boot", "kernel", "sysctl", "vm.swappiness")).value == 10


def test_sysctl_scanner_precedence_filtering_and_types(tmp_path: Path) -> None:
    etc_dir = tmp_path / "etc"
    sysctl_d = etc_dir / "sysctl.d"
    sysctl_d.mkdir(parents=True)

    (etc_dir / "sysctl.conf").write_text(MOCK_SYSCTL_CONF, encoding="utf-8")
    (sysctl_d / "10-tuning.conf").write_text(MOCK_SYSCTL_DROPIN_10, encoding="utf-8")
    (sysctl_d / "99-custom.conf").write_text(MOCK_SYSCTL_DROPIN_99, encoding="utf-8")
    (sysctl_d / "README.txt").write_text("vm.swappiness = 99\n", encoding="utf-8")

    claims = ClaimRegistry()
    claims.add(
        SysctlClaim("net.ipv6.conf.all.disable_ipv6"),
        SysctlClaim("net.ipv6.conf.default.disable_ipv6"),
        by="networking",
    )
    mod = sysctl.scan(SystemContext(tmp_path), claims)

    assert mod is not None
    assert mod.sysctl == {
        "vm.swappiness": 10,
        "net.ipv4.ip_forward": 1,
        "net.core.rmem_max": 16777216,
        "net.ipv4.tcp_congestion_control": "bbr",
        "net.ipv4.tcp_rmem": "4096 87380 6291456",
        "kernel.sched_rt_runtime_us": -1,
        "vm.dirty_ratio": 15,
    }
    assert mod.resolve_claims() == set()

    cfg = emit_config(mod, source="boot.sysctl", prefix=mod.prefix)
    assert cfg.get(("boot", "kernel", "sysctl", "vm.swappiness")).value == 10
    assert cfg.get(("boot", "kernel", "sysctl", "net.core.rmem_max")).value == 16777216
    assert (
        cfg.get(("boot", "kernel", "sysctl", "net.ipv4.tcp_congestion_control")).value
        == "bbr"
    )

    rendered = NixRenderer().render_configuration(cfg)
    assert '"vm.swappiness" = 10;' in rendered
    assert '"net.ipv4.tcp_congestion_control" = "bbr";' in rendered


def test_sysctl_scanner_keeps_float_like_values_as_strings(tmp_path: Path) -> None:
    etc_dir = tmp_path / "etc"
    etc_dir.mkdir(parents=True)
    (etc_dir / "sysctl.conf").write_text("custom.version = 1.5\n", encoding="utf-8")

    mod = sysctl.scan(SystemContext(tmp_path))

    assert mod is not None
    assert mod.sysctl == {"custom.version": "1.5"}
    assert isinstance(mod.sysctl["custom.version"], str)


def test_sysctl_scanner_skips_ignored_host_path_and_conflicting_keys(
    tmp_path: Path,
) -> None:
    etc_dir = tmp_path / "etc"
    etc_dir.mkdir(parents=True)
    (etc_dir / "sysctl.conf").write_text(
        "\n".join(
            [
                "kernel.poweroff_cmd = /sbin/poweroff",
                "kernel.core_pattern = |/usr/share/apport/apport -p%p -s%s -c%c",
                "kernel.modprobe = /sbin/modprobe",
                "kernel.hotplug = /sbin/hotplug",
                "net.ipv6.conf.default.use_tempaddr = 2",
                "net.ipv6.conf.all.disable_ipv6 = 0",
                "net.ipv6.conf.default.disable_ipv6 = 0",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    assert sysctl.scan(SystemContext(tmp_path)) is None


def test_sysctl_scanner_filters_ignored_keys_while_keeping_valid_ones(
    tmp_path: Path,
) -> None:
    etc_dir = tmp_path / "etc"
    etc_dir.mkdir(parents=True)
    (etc_dir / "sysctl.conf").write_text(
        "\n".join(
            [
                "kernel.poweroff_cmd = /sbin/poweroff",
                "kernel.core_pattern = |/usr/lib/systemd/systemd-coredump %P %u %g %s %t %c %h",
                "net.ipv6.conf.all.disable_ipv6 = 0",
                "vm.swappiness = 10",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    mod = sysctl.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.sysctl == {"vm.swappiness": 10}


@pytest.mark.nix_eval
def test_sysctl_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    etc_dir = tmp_path / "etc"
    sysctl_d = etc_dir / "sysctl.d"
    sysctl_d.mkdir(parents=True)

    (etc_dir / "sysctl.conf").write_text(MOCK_SYSCTL_CONF, encoding="utf-8")
    (sysctl_d / "10-tuning.conf").write_text(MOCK_SYSCTL_DROPIN_10, encoding="utf-8")
    (sysctl_d / "99-custom.conf").write_text(MOCK_SYSCTL_DROPIN_99, encoding="utf-8")
    (sysctl_d / "99-host-paths.conf").write_text(
        "kernel.poweroff_cmd = /sbin/poweroff\n"
        "kernel.core_pattern = |/usr/share/apport/apport\n"
        "net.ipv6.conf.default.use_tempaddr = 2\n"
        "net.ipv6.conf.all.disable_ipv6 = 0\n",
        encoding="utf-8",
    )

    mod = sysctl.scan(SystemContext(tmp_path))
    assert mod is not None
    assert assert_nix_evaluates(mod).ok
