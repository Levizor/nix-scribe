from nix_scribe.lib.parsers.libvirt import parse_qemu_bridge_conf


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
