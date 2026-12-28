from nix_scribe.lib.parsers.kv import is_truthy, parse_kv, parse_space_kv


def test_parse_kv_dotted_keys():
    content = """
    net.ipv6.conf.all.disable_ipv6 = 1
    net.ipv6.conf.default.disable_ipv6 = true
    # comment
    """
    result = parse_kv(content)
    assert result["net.ipv6.conf.all.disable_ipv6"] == "1"
    assert result["net.ipv6.conf.default.disable_ipv6"] == "true"


def test_is_truthy():
    assert is_truthy(True) is True
    assert is_truthy(False) is False
    assert is_truthy(1) is True
    assert is_truthy(0) is False
    assert is_truthy("1") is True
    assert is_truthy("0") is False
    assert is_truthy("true") is True
    assert is_truthy("True") is True
    assert is_truthy("yes") is True
    assert is_truthy("on") is True
    assert is_truthy("false") is False
    assert is_truthy(None) is False


def test_parse_space_kv():
    content = """
    # /boot/loader/loader.conf
    default nixos-generation-1.conf
    timeout 10
    console-mode max
    editor no
    """
    res = parse_space_kv(content)
    assert res["default"] == "nixos-generation-1.conf"
    assert res["timeout"] == "10"
    assert res["console-mode"] == "max"
    assert res["editor"] == "no"


def test_parse_kv_strip_inline_comments():
    content = """\
# Master configuration
user = "libvirt-qemu" # ubuntu default
group = 'kvm'
firewall_backend = "nftables"
#commented_out = "ignored"
max_files = 32768 # trailing comment
description = "vm #1"
"""
    assert parse_kv(content, strip_inline_comments=True) == {
        "user": "libvirt-qemu",
        "group": "kvm",
        "firewall_backend": "nftables",
        "max_files": "32768",
        "description": "vm #1",
    }


def test_parse_kv_preserves_inline_hash_by_default():
    assert parse_kv("color = #ff00aa\n") == {"color": "#ff00aa"}


def test_parse_space_kv_preserves_single_quote_char():
    assert parse_space_kv('delimiter "\n') == {"delimiter": '"'}
    assert parse_space_kv("delimiter '\n") == {"delimiter": "'"}
