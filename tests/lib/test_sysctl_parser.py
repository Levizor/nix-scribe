from nix_scribe.lib.parsers.sysctl import parse_sysctl


def test_parse_sysctl_basic_and_comments() -> None:
    content = """\
# Hash comment
; Semicolon comment
   # Indented comment

vm.swappiness = 10
net.ipv4.ip_forward=1
net.ipv4.tcp_rmem = 4096 87380 6291456
kernel.sched_rt_runtime_us = -1
"""
    assert parse_sysctl(content) == {
        "vm.swappiness": "10",
        "net.ipv4.ip_forward": "1",
        "net.ipv4.tcp_rmem": "4096 87380 6291456",
        "kernel.sched_rt_runtime_us": "-1",
    }


def test_parse_sysctl_ignore_error_prefix_and_glob_exclusion() -> None:
    content = """\
-net.ipv4.conf.all.rp_filter = 1
-net.ipv4.conf.lo.rp_filter
- vm.vfs_cache_pressure = 50
"""
    assert parse_sysctl(content) == {
        "net.ipv4.conf.all.rp_filter": "1",
        "vm.vfs_cache_pressure": "50",
    }


def test_parse_sysctl_separator_normalization() -> None:
    content = """\
net/ipv4/ip_forward = 1
net/ipv4/conf/enp3s0.200/forwarding = 1
net.ipv4.conf.enp3s0/300.forwarding = 1
"""
    assert parse_sysctl(content) == {
        "net.ipv4.ip_forward": "1",
        "net.ipv4.conf.enp3s0/200.forwarding": "1",
        "net.ipv4.conf.enp3s0/300.forwarding": "1",
    }


def test_parse_sysctl_preserves_equals_and_special_chars_in_value() -> None:
    content = """\
kernel.core_pattern = |/bin/false
kernel.hostname = host=1
net.core.default_qdisc = fq
"""
    assert parse_sysctl(content) == {
        "kernel.core_pattern": "|/bin/false",
        "kernel.hostname": "host=1",
        "net.core.default_qdisc": "fq",
    }


def test_parse_sysctl_later_entry_overrides_earlier() -> None:
    content = """\
net/ipv4/ip_forward = 1
-net.ipv4.ip_forward = 0
"""
    assert parse_sysctl(content) == {
        "net.ipv4.ip_forward": "0",
    }
