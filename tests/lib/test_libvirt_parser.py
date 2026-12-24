from nix_scribe.lib.parsers.libvirt import parse_libvirt_conf, parse_qemu_bridge_conf


def test_parse_libvirt_conf_handles_quotes_and_inline_comments() -> None:
    content = """\
# Master configuration
user = "libvirt-qemu" # ubuntu default
group = 'kvm'
firewall_backend = "nftables"
#commented_out = "ignored"
max_files = 32768 # trailing comment
"""
    assert parse_libvirt_conf(content) == {
        "user": "libvirt-qemu",
        "group": "kvm",
        "firewall_backend": "nftables",
        "max_files": "32768",
    }


def test_parse_libvirt_conf_preserves_hash_inside_quotes() -> None:
    content = 'description = "vm #1"\n'
    assert parse_libvirt_conf(content) == {"description": "vm #1"}


def test_parse_qemu_bridge_conf_directives() -> None:
    content = """\
# QEMU bridge ACL
allow virbr0
allow br0 # custom bridge
deny br1
include /etc/qemu/extra.conf
malformed_line
"""
    assert parse_qemu_bridge_conf(content) == {
        "allow": ["virbr0", "br0"],
        "deny": ["br1"],
        "include": ["/etc/qemu/extra.conf"],
    }
